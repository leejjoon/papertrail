"""papertrail inbox: receive hand-downloaded papers, check them, convert only on request."""
import json
import shutil
import sqlite3
import threading
import zipfile

import pytest

from papertrail.inbox import Inbox, InboxError, NeedsConfirm

SMITH_DOI_TEXT = "Telluric lines in the near infrared, doi:10.1051/0004-6361/201900001"
needs_pdftotext = pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs poppler's pdftotext")


def make_pdf(text: str) -> bytes:
    """A one-page PDF whose text layer is `text` (ASCII, no parentheses)."""
    stream = f"BT /F1 10 Tf 20 700 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def make_epub(tmp_path, text: str) -> bytes:
    path = tmp_path / "x.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("OEBPS/ch1.xhtml", f"<html><body><p>{text}</p></body></html>")
    return path.read_bytes()


PAPERS = [
    {"key": "Smith2020", "bibcode": "2020A&A...600A...1S", "doc_id": "2020A+A...600A...1S",
     "doi": "10.1051/0004-6361/201900001", "title": "Telluric lines in the near infrared",
     "year": 2020, "authors": ["Smith, A."], "arxiv_only": False, "links": {}},
    {"key": "Li2025", "bibcode": "2025arXiv250706357L", "doc_id": "2025arXiv250706357L",
     "doi": "10.48550/arXiv.2507.06357", "title": "Differentiable stellar atmospheres",
     "year": 2025, "authors": ["Li, J."], "arxiv_only": True, "links": {}},
    {"key": "Jax2018", "bibcode": None, "doc_id": None, "doi": None, "title": "JAX", "year": 2018,
     "authors": [], "arxiv_only": False, "links": {}},
    {"key": "Old2010", "bibcode": "2010ApJ...700....1O", "doc_id": "2010ApJ...700....1O",
     "doi": "10.1088/0004-637X/700/1/1", "title": "Already here", "year": 2010, "authors": [],
     "arxiv_only": False, "links": {}},
]


@pytest.fixture
def corpus(tmp_path):
    root = tmp_path / "corpus"
    (root / "data").mkdir(parents=True)
    (root / "corpus.yaml").write_text("corpus:\n  name: t\n")
    con = sqlite3.connect(root / "data" / "kb.sqlite")
    con.execute("CREATE TABLE docs (doc_id TEXT PRIMARY KEY, has_fulltext INTEGER)")
    con.execute("INSERT INTO docs VALUES ('2010ApJ...700....1O', 1)")
    con.commit()
    con.close()
    return root


def inbox_for(tmp_path, corpus, papers=PAPERS, ask_above=30, runner=None):
    wanted = tmp_path / "wanted.json"
    wanted.write_text(json.dumps({"corpus": str(corpus), "sources": str(corpus / "sources"),
                                  "convert_ask_above": ask_above, "papers": papers}))
    calls = []

    def fake(cmd):
        calls.append(cmd)
        return 0, "converted"

    box = Inbox(wanted, runner=runner or fake)
    return box, calls


@needs_pdftotext
def test_publisher_pdf_with_its_doi_is_received(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    got = box.receive("Smith2020", make_pdf("doi:10.1051/0004-6361/201900001 Smith 2020"))
    assert got == {"file": "2020A+A...600A...1S.pdf", "verified": True, "note": "DOI found"}
    assert box.status("Smith2020") == "received"
    rec = json.loads((corpus / "sources" / "manifest.json").read_text())["2020A&A...600A...1S"]
    assert (rec["file"], rec["fulltext_source"], rec["verified"]) == ("2020A+A...600A...1S.pdf", "publisher_pdf", True)


@needs_pdftotext
def test_wrong_paper_needs_keep_anyway(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    with pytest.raises(InboxError) as e:
        box.receive("Smith2020", make_pdf("An unrelated paper about galaxies"))
    assert e.value.needs_force and box.status("Smith2020") == "missing"
    got = box.receive("Smith2020", make_pdf("An unrelated paper about galaxies"), force=True)
    assert got["verified"] is False
    rec = json.loads((corpus / "sources" / "manifest.json").read_text())["2020A&A...600A...1S"]
    assert rec["check"].startswith("kept anyway")


@needs_pdftotext
def test_arxiv_preprint_of_a_published_paper_is_refused_even_with_force(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    with pytest.raises(InboxError) as e:
        box.receive("Smith2020", make_pdf("arXiv:2001.01234v2 [astro-ph.EP] 3 Jan 2020 Telluric lines in the near infrared"),
                    force=True)
    assert "arXiv preprint" in str(e.value) and not e.value.needs_force
    assert box.status("Smith2020") == "missing"


@needs_pdftotext
def test_arxiv_only_paper_from_arxiv_is_received(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    got = box.receive("Li2025", make_pdf("arXiv:2507.06357v1 Differentiable stellar atmospheres"))
    assert got["verified"]
    rec = json.loads((corpus / "sources" / "manifest.json").read_text())["2025arXiv250706357L"]
    assert rec["fulltext_source"] == "arxiv_pdf"


@needs_pdftotext
def test_overlay_journal_arxiv_pdf_is_received(tmp_path, corpus):
    ojap = {"key": "Ting2026", "bibcode": "2026OJAp....971333T", "doc_id": "2026OJAp....971333T",
            "doi": "10.33232/001c.171333", "title": "The Payne Zero", "year": 2026, "authors": [],
            "arxiv_only": False, "published_on_arxiv": True, "links": {}}
    box, _ = inbox_for(tmp_path, corpus, papers=[ojap])
    got = box.receive("Ting2026", make_pdf("arXiv:2607.24141v2 [astro-ph.SR] 18 Sep 2026 The Payne Zero"))
    assert got["verified"]
    rec = json.loads((corpus / "sources" / "manifest.json").read_text())["2026OJAp....971333T"]
    assert rec["fulltext_source"] == "publisher_pdf"


def test_epub_with_doi_is_received(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    got = box.receive("Smith2020", make_epub(tmp_path, "Telluric lines. doi:10.1051/0004-6361/201900001"))
    assert got["file"] == "2020A+A...600A...1S.epub" and got["verified"]


def test_title_without_doi_needs_keep_anyway(tmp_path, corpus):
    # an unstamped preprint carries the title too
    box, _ = inbox_for(tmp_path, corpus)
    with pytest.raises(InboxError) as e:
        box.receive("Smith2020", make_epub(tmp_path, "Telluric Lines in the Near-Infrared, by Smith"))
    assert e.value.needs_force and "not a preprint" in str(e.value)


@needs_pdftotext
def test_arxiv_stamp_with_the_doi_needs_keep_anyway(tmp_path, corpus):
    # an overlay journal (OJAp) publishes on arXiv with its DOI on the page
    box, _ = inbox_for(tmp_path, corpus)
    pdf = make_pdf("arXiv:2001.01234v2 [astro-ph.EP] 3 Jan 2020 doi:10.1051/0004-6361/201900001")
    with pytest.raises(InboxError) as e:
        box.receive("Smith2020", pdf)
    assert e.value.needs_force and "OJAp" in str(e.value)


def test_arxiv_ids_in_the_references_are_not_a_stamp(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    epub = make_epub(tmp_path, "doi:10.1051/0004-6361/201900001 ... References: Jones 2020, arXiv:2001.01234")
    assert box.receive("Smith2020", epub)["verified"]


def test_paper_without_an_id_is_refused(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    assert box.status("Jax2018") == "needs an id"
    with pytest.raises(InboxError, match="no ADS bibcode or DOI"):
        box.receive("Jax2018", make_pdf("JAX"))


def test_not_a_pdf_or_epub_is_refused(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    with pytest.raises(InboxError, match="not a PDF or EPUB"):
        box.receive("Smith2020", b"<html>login page</html>")
    assert not list((corpus / "sources").glob("*"))


def test_paper_in_the_corpus_is_refused(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    assert box.status("Old2010") == "converted"
    with pytest.raises(InboxError, match="already in the corpus"):
        box.receive("Old2010", make_pdf("x"))


def test_second_upload_needs_replace(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    epub = make_epub(tmp_path, "doi 10.1051/0004-6361/201900001")
    box.receive("Smith2020", epub)
    with pytest.raises(InboxError, match="already received"):
        box.receive("Smith2020", epub)
    box.receive("Smith2020", epub, replace=True)


def test_unknown_key_is_404(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    with pytest.raises(InboxError) as e:
        box.receive("../../etc/passwd", b"%PDF-")
    assert e.value.status == 404


def received(box, tmp_path, keys):
    for k in keys:
        p = box.papers[k]
        box.sources.mkdir(parents=True, exist_ok=True)
        (box.sources / f"{p['doc_id']}.pdf").write_bytes(make_pdf(p["title"]))


def many_papers(n):
    return [{"key": f"P{i}", "bibcode": f"2020X.....{i:03d}", "doc_id": f"2020X.....{i:03d}",
             "doi": f"10.1/{i}", "title": f"Paper {i}", "year": 2020, "authors": ["A"],
             "arxiv_only": False, "links": {}} for i in range(n)]


def test_convert_asks_above_the_threshold(tmp_path, corpus):
    box, calls = inbox_for(tmp_path, corpus, papers=many_papers(4), ask_above=3)
    received(box, tmp_path, ["P0", "P1", "P2", "P3"])
    with pytest.raises(NeedsConfirm) as e:
        box.convert()
    assert (e.value.count, e.value.ask_above) == (4, 3) and calls == []
    assert box.convert(confirm=True) == 4
    box.wait()
    assert len(calls) == 4 and all(j.state == "done" for j in box.jobs.values())


def test_convert_at_the_threshold_needs_no_confirmation(tmp_path, corpus):
    box, calls = inbox_for(tmp_path, corpus, papers=many_papers(3), ask_above=3)
    received(box, tmp_path, ["P0", "P1", "P2"])
    assert box.convert() == 3


def test_ingest_command_never_creates_a_corpus(tmp_path, corpus):
    box, calls = inbox_for(tmp_path, corpus)
    received(box, tmp_path, ["Smith2020", "Li2025"])
    box.convert()
    box.wait()
    assert len(calls) == 2
    for cmd in calls:
        assert "--init-corpus" not in cmd
        assert cmd[cmd.index("--corpus") + 1] == str(corpus)
    sources = {c[c.index("--doc-id") + 1]: c[c.index("--fulltext-source") + 1] for c in calls}
    assert sources == {"2020A+A...600A...1S": "publisher_pdf", "2025arXiv250706357L": "arxiv_pdf"}


def test_convert_refuses_without_a_corpus(tmp_path, corpus):
    (corpus / "corpus.yaml").unlink()
    box, calls = inbox_for(tmp_path, corpus)
    received(box, tmp_path, ["Smith2020"])
    with pytest.raises(InboxError, match="never creates one"):
        box.convert()


def test_conversions_run_one_at_a_time(tmp_path, corpus):
    running, peak, lock = [0], [0], threading.Lock()

    def slow(cmd):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        threading.Event().wait(0.05)
        with lock:
            running[0] -= 1
        return 1, "Datalab error: out of credits"

    box, _ = inbox_for(tmp_path, corpus, papers=many_papers(3), runner=slow)
    received(box, tmp_path, ["P0", "P1", "P2"])
    box.convert(["P0", "P1"])
    box.convert(["P2"])
    box.wait()
    assert peak[0] == 1
    assert {j.state for j in box.jobs.values()} == {"failed"}
    assert box.jobs["P0"].message == "Datalab error: out of credits"


def test_api_upload_and_convert(tmp_path, corpus):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from papertrail.web.inbox_app import create_app

    box, calls = inbox_for(tmp_path, corpus, ask_above=0)
    client = TestClient(create_app(box))
    assert "papertrail inbox" in client.get("/").text
    epub = make_epub(tmp_path, "doi 10.1051/0004-6361/201900001")
    r = client.post("/api/upload/Smith2020", files={"file": ("a.epub", epub)})
    assert r.status_code == 200 and r.json()["verified"]
    r = client.post("/api/upload/Smith2020", files={"file": ("a.epub", epub)})
    assert r.status_code == 409
    r = client.post("/api/convert", json={})
    assert r.status_code == 409 and r.json() == {"needs_confirm": 1, "ask_above": 0}
    assert client.post("/api/convert", json={"confirm": True}).json() == {"queued": 1}
    box.wait()
    rows = {p["key"]: p for p in client.get("/api/papers").json()["papers"]}
    assert rows["Smith2020"]["job"]["state"] == "done"


def test_last_line_skips_progress_bars():
    from papertrail.inbox import _last_line
    out = "Ready: X - 362 nodes\nIndexing: 100%|##########| 2/2 [00:00<00:00]"
    assert _last_line(out) == "Ready: X - 362 nodes"


def test_default_runner_runs_in_the_corpus_folder(tmp_path, corpus):
    wanted = tmp_path / "w.json"
    wanted.write_text(json.dumps({"corpus": str(corpus), "papers": []}))
    from unittest import mock
    with mock.patch("papertrail.inbox.subprocess.run") as run:
        run.return_value = mock.Mock(returncode=0, stdout="ok", stderr="")
        Inbox(wanted).runner(["x"])
    assert run.call_args.kwargs["cwd"] == corpus


def test_epub_reference_list_is_not_read(tmp_path, corpus):
    # a paper that cites Smith2020 must not verify as Smith2020
    box, _ = inbox_for(tmp_path, corpus)
    filler = "Body text. " * 4000
    epub = make_epub(tmp_path, f"Another paper. {filler} References: Smith 2020, {SMITH_DOI_TEXT}")
    with pytest.raises(InboxError) as e:
        box.receive("Smith2020", epub)
    assert e.value.needs_force
