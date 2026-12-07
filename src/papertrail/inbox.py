"""Inbox: papers a corpus still needs, downloaded by hand and handed over through a web page.

The wanted list (JSON, written by the corpus's consumer, e.g. paper-orchestra's
`run_steps.py fulltexts`) names each paper:

    {"corpus": "<corpus root>", "sources": "<dir for the files>", "convert_ask_above": 30,
     "papers": [{"key", "bibcode", "doc_id", "doi", "title", "year", "authors",
                 "arxiv_only", "published_on_arxiv", "links": {"publisher", "ads", "arxiv"},
                 "reason"}]}

`arxiv_only`: the paper exists only on arXiv. `published_on_arxiv`: the journal publishes its
version of record on arXiv (an overlay journal such as The Open Journal of Astrophysics), so
an arXiv PDF of it is the publisher's version.

The user downloads a paper in their own browser and drops the file on its row. The file is
checked (PDF or EPUB; its first pages name the paper's DOI or title; a published paper must
not be an arXiv preprint), saved as `<sources>/<doc_id>.<pdf|epub>` and recorded in
`<sources>/manifest.json`. Conversion into the corpus (`ingest-pdf`, which costs Datalab
credits, or `ingest-epub`) runs only when asked, one paper at a time, and never creates a
corpus or replaces a paper already in it.

Rows are addressed by citation key; file paths are built here from the wanted list, never
from anything the client sends.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

MAX_BYTES = 200 * 1024 * 1024
EPUB_HEAD_CHARS = 30_000
# arXiv's margin stamp: "arXiv:2001.01234v2 [astro-ph.EP] 3 Jan 2020". The version, category
# and date together keep reference-list entries ("arXiv:2001.01234") from matching.
_ARXIV_STAMP = re.compile(r"arXiv:\s*\d{4}\.\d{4,5}v\d+\s*\[[\w.\-]+\]\s*\d{1,2}\s*[A-Z][a-z]{2}\s*\d{4}")


class InboxError(Exception):
    """A request the inbox refuses. `needs_force`: the user may keep the file anyway."""

    def __init__(self, message: str, *, status: int = 400, needs_force: bool = False):
        super().__init__(message)
        self.status = status
        self.needs_force = needs_force


class NeedsConfirm(Exception):
    def __init__(self, count: int, ask_above: int):
        super().__init__(f"{count} papers to convert (more than {ask_above}); confirm first")
        self.count, self.ask_above = count, ask_above


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def file_kind(data: bytes, path: Optional[Path] = None) -> Optional[str]:
    """'pdf', 'epub' or None, from the bytes themselves (never from the file name)."""
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:2] == b"PK" and path is not None:
        try:
            with zipfile.ZipFile(path) as z:
                if z.read("mimetype").strip() == b"application/epub+zip":
                    return "epub"
        except (zipfile.BadZipFile, KeyError, OSError):
            return None
    return None


def first_pages_text(path: Path, kind: str) -> str:
    """Text of the first pages (PDF, via poppler's pdftotext) or first documents (EPUB).
    Empty if there is no text layer or no way to read it."""
    if kind == "pdf":
        if not shutil.which("pdftotext"):
            return ""
        try:
            out = subprocess.run(["pdftotext", "-l", "2", str(path), "-"], capture_output=True,
                                 timeout=60)
            return out.stdout.decode("utf-8", "replace")
        except (subprocess.TimeoutExpired, OSError):
            return ""
    # Only the opening text: further in, the reference list names other papers' titles,
    # DOIs and arXiv ids. 30k characters keeps every own-DOI match in the test sample.
    parts = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name.lower().endswith((".xhtml", ".html", ".htm")):
                parts.append(re.sub(r"<[^>]+>", " ", z.read(name).decode("utf-8", "replace")))
                if sum(map(len, parts)) > EPUB_HEAD_CHARS:
                    break
    return " ".join(parts)[:EPUB_HEAD_CHARS]


def check_text(paper: Dict, text: str) -> Tuple[bool, str]:
    """(ok, note). Not ok means the user may still keep the file ("keep anyway"); an arXiv
    preprint of a published paper raises instead.

    A published paper is verified only by its DOI: preprints carry the title too, and not
    every arXiv PDF has the arXiv stamp, so a title match alone is not enough."""
    if not text.strip():
        return False, "no text layer to check (a scan?): keep it only if it is this paper"
    flat = _norm(text)
    doi = _norm(paper.get("doi") or "")
    title = _norm(paper.get("title") or "")[:120]
    title_found = bool(title) and title in flat
    if paper.get("arxiv_only") or paper.get("published_on_arxiv"):
        arxiv_id = _norm((paper.get("doi") or "").split("arXiv.", 1)[-1]) if paper.get("arxiv_only") else ""
        if doi and doi in flat:
            return True, "DOI found"
        if (arxiv_id and arxiv_id in flat) or title_found:
            return True, "arXiv id found" if arxiv_id and arxiv_id in flat else "title found"
        return False, "neither the arXiv id nor the title is on the first pages: is this the right paper?"
    doi_found = bool(doi) and doi in flat
    if _ARXIV_STAMP.search(text):
        if not doi_found:
            raise InboxError("this is an arXiv preprint, but the paper has a published version: "
                             "download the publisher's version", status=409)
        # e.g. The Open Journal of Astrophysics publishes on arXiv, with its DOI on the page
        return False, ("arXiv stamp and the DOI: keep it only if the journal publishes on arXiv "
                       "(e.g. OJAp); otherwise download the publisher's version")
    if doi_found:
        return True, "DOI found"
    if title_found:
        return False, ("the title is on the first pages but not the DOI: keep it only if this is "
                       "the publisher's version, not a preprint")
    return False, "neither the DOI nor the title is on the first pages: is this the right paper?"


@dataclass
class Job:
    state: str = "queued"          # queued, running, done, failed
    message: str = ""


Runner = Callable[[List[str]], Tuple[int, str]]


def _run(cmd: List[str], cwd: Optional[Path] = None) -> Tuple[int, str]:
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    return r.returncode, (r.stdout + "\n" + r.stderr).strip()


def _last_line(out: str) -> str:
    """The last line worth showing: not a progress bar."""
    lines = [l for l in (out or "").splitlines() if l.strip() and "%|" not in l]
    return lines[-1] if lines else ""


@dataclass
class Inbox:
    wanted_path: Path
    # Default: run in the corpus folder, so papertrail's .env lookup (which searches upward
    # from the working directory) finds the Datalab key however the inbox was launched.
    runner: Optional[Runner] = None
    ask_above: Optional[int] = None
    jobs: Dict[str, Job] = field(default_factory=dict)

    def __post_init__(self):
        self.wanted_path = Path(self.wanted_path)
        data = json.loads(self.wanted_path.read_text())
        self.corpus = Path(data["corpus"])
        self.sources = Path(data.get("sources") or self.corpus / "sources")
        if self.ask_above is None:
            self.ask_above = int(data.get("convert_ask_above", 30))
        self.papers: Dict[str, Dict] = {p["key"]: p for p in data["papers"]}
        self._lock = threading.Lock()
        self._queue: List[str] = []
        self._worker: Optional[threading.Thread] = None
        if self.runner is None:
            self.runner = lambda cmd: _run(cmd, cwd=self.corpus)

    # --- state ----------------------------------------------------------------------------
    def _in_corpus(self, doc_id: Optional[str]) -> bool:
        db = self.corpus / "data" / "kb.sqlite"
        if not doc_id or not db.exists():
            return False
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT has_fulltext FROM docs WHERE doc_id=?", (doc_id,)).fetchone()
        finally:
            con.close()
        return bool(row and row[0])

    def file_for(self, paper: Dict) -> Optional[Path]:
        if not paper.get("doc_id"):
            return None
        for ext in ("epub", "pdf"):
            p = self.sources / f"{paper['doc_id']}.{ext}"
            if p.exists():
                return p
        return None

    def status(self, key: str) -> str:
        p = self.papers[key]
        if not p.get("doc_id"):
            return "needs an id"
        if self._in_corpus(p["doc_id"]):
            return "converted"
        return "received" if self.file_for(p) else "missing"

    def rows(self) -> List[Dict]:
        out = []
        for key, p in self.papers.items():
            job = self.jobs.get(key)
            out.append({**p, "status": self.status(key),
                        "job": {"state": job.state, "message": job.message} if job else None})
        return out

    def _manifest(self) -> Dict:
        path = self.sources / "manifest.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def _save_manifest(self, manifest: Dict) -> None:
        path = self.sources / "manifest.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
        os.replace(tmp, path)

    # --- receiving a file -----------------------------------------------------------------
    def receive(self, key: str, data: bytes, *, force: bool = False, replace: bool = False) -> Dict:
        paper = self.papers.get(key)
        if paper is None:
            raise InboxError(f"unknown key {key!r}", status=404)
        if not paper.get("doc_id"):
            raise InboxError("this paper has no ADS bibcode or DOI, so the corpus can't link it; "
                             "give it an id in the bibliography first", status=409)
        if self._in_corpus(paper["doc_id"]):
            raise InboxError("already in the corpus", status=409)
        if len(data) > MAX_BYTES:
            raise InboxError("file too large", status=413)
        existing = self.file_for(paper)
        if existing and not replace:
            raise InboxError(f"already received as {existing.name}; replace it to upload again",
                             status=409)
        self.sources.mkdir(parents=True, exist_ok=True)
        tmp = self.sources / f".inbox-{paper['doc_id']}.part"
        tmp.write_bytes(data)
        try:
            kind = file_kind(data, tmp)
            if kind is None:
                raise InboxError("not a PDF or EPUB file")
            ok, note = check_text(paper, first_pages_text(tmp, kind))
            if not ok and not force:
                raise InboxError(note, status=409, needs_force=True)
            dest = self.sources / f"{paper['doc_id']}.{kind}"
            with self._lock:
                if existing and existing != dest:
                    existing.unlink()
                os.replace(tmp, dest)
                manifest = self._manifest()
                manifest[paper.get("bibcode") or paper["doc_id"]] = {
                    "status": "ok", "file": dest.name, "source": "inbox (downloaded by hand)",
                    "key": key, "doi": paper.get("doi"),
                    "fulltext_source": ("arxiv" if paper.get("arxiv_only") else "publisher") + f"_{kind}",
                    "verified": ok, "check": note if ok else f"kept anyway: {note}",
                    "received": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
                self._save_manifest(manifest)
            return {"file": dest.name, "verified": ok, "note": note}
        finally:
            if tmp.exists():
                tmp.unlink()

    def identify(self, path: Path) -> Dict:
        """Which wanted paper is this file? Checks it against every paper still to receive.

        Returns {"key": the one verified match or None, "verified": [keys], "probable": [keys
        that matched only by title or need keep-anyway], "refused": {key: reason}, "error": str}."""
        path = Path(path)
        try:
            head = path.read_bytes()[:8]
        except OSError as e:
            return {"key": None, "verified": [], "probable": [], "refused": {}, "error": str(e)}
        kind = file_kind(head, path)
        if kind is None:
            return {"key": None, "verified": [], "probable": [], "refused": {},
                    "error": "not a PDF or EPUB file"}
        text = first_pages_text(path, kind)
        verified, probable, refused = [], [], {}
        for key, paper in self.papers.items():
            if self.status(key) not in ("missing", "received"):
                continue
            try:
                ok, note = check_text(paper, text)
            except InboxError as e:
                # only counts if the file looks like this paper at all
                if _norm(paper.get("title") or "")[:120] in _norm(text):
                    refused[key] = str(e)
                continue
            if ok:
                verified.append(key)
            elif note.startswith(("the title is on the first pages", "arXiv stamp and the DOI")):
                probable.append(key)
        return {"key": verified[0] if len(verified) == 1 else None, "verified": verified,
                "probable": probable, "refused": refused, "error": "" if text.strip() else
                "no text layer (a scan?): name the paper with --key and use --force"}

    # --- converting -----------------------------------------------------------------------
    def ingest_command(self, paper: Dict, path: Path) -> List[str]:
        kind = path.suffix.lstrip(".")
        source = ("arxiv" if paper.get("arxiv_only") else "publisher") + f"_{kind}"
        cmd = [sys.executable, "-m", "papertrail.cli", f"ingest-{kind}", str(path),
               "--corpus", str(self.corpus), "--doc-id", paper["doc_id"], "--fulltext-source", source]
        if paper.get("title"):
            cmd += ["--title", paper["title"]]
        if paper.get("year"):
            cmd += ["--year", str(paper["year"])]
        if paper.get("authors"):
            cmd += ["--authors", *paper["authors"]]
        if kind == "pdf":
            cmd += ["--mode", "accurate"]
        return cmd  # never --init-corpus

    def convert(self, keys: Optional[List[str]] = None, *, confirm: bool = False) -> int:
        """Queue received papers for conversion; returns how many were queued."""
        if not (self.corpus / "corpus.yaml").exists():
            raise InboxError(f"no corpus at {self.corpus} (corpus.yaml missing); the inbox never "
                             "creates one", status=409)
        with self._lock:
            busy = {k for k, j in self.jobs.items() if j.state in ("queued", "running")}
        pool = keys if keys is not None else list(self.papers)
        todo = [k for k in pool if k in self.papers and k not in busy and self.status(k) == "received"]
        if len(todo) > self.ask_above and not confirm:
            raise NeedsConfirm(len(todo), self.ask_above)
        with self._lock:
            for k in todo:
                self.jobs[k] = Job()
                self._queue.append(k)
            if todo and self._worker is None:
                self._worker = threading.Thread(target=self._work, daemon=True)
                self._worker.start()
        return len(todo)

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._worker = None  # under the lock, so convert() starts a new worker
                    return
                key = self._queue.pop(0)
                self.jobs[key].state = "running"
            paper = self.papers[key]
            path = self.file_for(paper)
            if path is None or self._in_corpus(paper["doc_id"]):
                state, msg = "failed", "file gone or paper already in the corpus"
            else:
                try:
                    code, out = self.runner(self.ingest_command(paper, path))
                    state = "done" if code == 0 else "failed"
                    msg = _last_line(out)
                except Exception as e:  # keep the worker alive for the rest of the queue
                    state, msg = "failed", str(e)
            with self._lock:
                self.jobs[key].state, self.jobs[key].message = state, msg

    def wait(self, timeout: float = 30) -> None:
        """Block until the queue is empty (for tests and scripts)."""
        worker = self._worker
        if worker is not None:
            worker.join(timeout)
