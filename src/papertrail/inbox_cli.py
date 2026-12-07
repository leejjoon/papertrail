"""`papertrail inbox`: hand downloaded papers to a corpus, from a terminal or a web page.

    papertrail inbox list    --wanted W [--missing]        what is still needed, with links
    papertrail inbox add     --wanted W FILE...             match each file to its paper (DOI, title)
    papertrail inbox add     --wanted W --key KEY FILE [--force] [--replace]
    papertrail inbox convert --wanted W [--key KEY ...] [--yes]
    papertrail inbox serve   --wanted W [--port 8020]       the web page (also: inbox --wanted W)

`add` and the page run the same checks (see papertrail.inbox). Files are copied into the
corpus's sources folder; the originals stay where they are unless --remove is given.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import List, Optional

from .inbox import Inbox, InboxError, NeedsConfirm

STATUS_ORDER = ("missing", "received", "needs an id", "converted")


def _short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def cmd_list(inbox: Inbox, args, out=print) -> int:
    rows = sorted(inbox.rows(), key=lambda r: (STATUS_ORDER.index(r["status"])
                                               if r["status"] in STATUS_ORDER else 9, r["key"]))
    if args.missing:
        rows = [r for r in rows if r["status"] == "missing"]
    counts = {s: sum(r["status"] == s for r in inbox.rows()) for s in STATUS_ORDER}
    out(" · ".join(f"{v} {k}" for k, v in counts.items() if v))
    for r in rows:
        tag = " [arXiv only]" if r.get("arxiv_only") else ""
        out(f"\n{r['status']:<11} {r['key']}  ({r.get('year') or '?'}){tag}")
        out(f"            {_short(r.get('title'), 90)}")
        if r["status"] == "missing":
            for name, url in (r.get("links") or {}).items():
                out(f"            {name}: {url}")
            if r.get("reason"):
                out(f"            ({r['reason']})")
        if r.get("job"):
            out(f"            conversion: {r['job']['state']} {r['job']['message']}")
    return 0


def _accept(inbox: Inbox, key: str, path: Path, args, out) -> bool:
    try:
        got = inbox.receive(key, path.read_bytes(), force=args.force, replace=args.replace)
    except InboxError as e:
        hint = " (add --force to keep it anyway)" if e.needs_force else ""
        out(f"  ✗ {path.name} → {key}: {e}{hint}")
        return False
    out(f"  ✓ {path.name} → {key}: saved as {got['file']} ({got['note']})")
    if args.remove:
        path.unlink()
    return True


def cmd_add(inbox: Inbox, args, out=print) -> int:
    files = [Path(f) for f in args.files]
    if args.key:
        if len(files) != 1:
            out("--key takes exactly one file")
            return 2
        return 0 if _accept(inbox, args.key, files[0], args, out) else 1
    failed = 0
    for path in files:
        if not path.is_file():
            out(f"  ✗ {path}: no such file")
            failed += 1
            continue
        m = inbox.identify(path)
        if m["key"]:
            failed += not _accept(inbox, m["key"], path, args, out)
        elif len(m["verified"]) > 1:
            out(f"  ? {path.name}: matches several papers ({', '.join(m['verified'])}); use --key")
            failed += 1
        elif m["refused"]:
            for k, why in m["refused"].items():
                out(f"  ✗ {path.name} → {k}: {why}")
            failed += 1
        elif m["probable"]:
            keys = ", ".join(m["probable"])
            out(f"  ? {path.name}: probably {keys}, but not verified by DOI; if it is the "
                f"publisher's version: papertrail inbox add --wanted {args.wanted} "
                f"--key {m['probable'][0]} --force '{path}'")
            failed += 1
        else:
            out(f"  ? {path.name}: matches no wanted paper"
                + (f" ({m['error']})" if m["error"] else ""))
            failed += 1
    return 1 if failed else 0


def cmd_convert(inbox: Inbox, args, out=print, ask=input) -> int:
    keys: Optional[List[str]] = args.key or None
    try:
        n = inbox.convert(keys)
    except NeedsConfirm as e:
        if not args.yes:
            answer = ask(f"{e.count} papers to convert (more than {e.ask_above}); PDFs use "
                         f"Datalab credits. Go ahead? [y/N] ")
            if answer.strip().lower() not in ("y", "yes"):
                out("Nothing converted.")
                return 1
        n = inbox.convert(keys, confirm=True)
    except InboxError as e:
        out(f"Refused: {e}")
        return 1
    if not n:
        out("Nothing to convert (no received papers).")
        return 0
    out(f"Converting {n} paper(s), one at a time…")
    shown = {}
    while True:
        for k, j in list(inbox.jobs.items()):
            if shown.get(k) != j.state and j.state in ("running", "done", "failed"):
                shown[k] = j.state
                out(f"  {j.state:<8} {k}" + (f": {j.message}" if j.message and j.state != "running" else ""))
        if not any(j.state in ("queued", "running") for j in inbox.jobs.values()):
            break
        time.sleep(0.2)
    failed = sum(j.state == "failed" for j in inbox.jobs.values())
    out(f"Done: {n - failed} converted, {failed} failed.")
    return 1 if failed else 0


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="papertrail inbox", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, help_):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--wanted", required=True, metavar="JSON", help="the wanted list")
        return sp

    sp = add("list", "list the papers, with links for the missing ones")
    sp.add_argument("--missing", action="store_true", help="only the missing ones")
    sp = add("add", "add downloaded files (matched to their papers by DOI or title)")
    sp.add_argument("files", nargs="+")
    sp.add_argument("--key", help="the paper this file is (skips matching)")
    sp.add_argument("--force", action="store_true", help="keep a file the check can't verify")
    sp.add_argument("--replace", action="store_true", help="replace a file already received")
    sp.add_argument("--remove", action="store_true", help="delete each original once it is saved")
    sp = add("convert", "convert received papers into the corpus")
    sp.add_argument("--key", action="append", help="only this paper (repeatable)")
    sp.add_argument("--yes", action="store_true", help="don't ask above the threshold")
    sp.add_argument("--ask-above", type=int, default=None)
    sp = add("serve", "the web page")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8020)
    sp.add_argument("--ask-above", type=int, default=None)
    return p


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("-") and argv[0] not in ("-h", "--help"):
        argv = ["serve"] + argv          # `papertrail inbox --wanted W` serves the page
    args = build_arg_parser().parse_args(argv)
    if args.cmd == "serve":
        from .web import inbox_app
        inbox_app.main(["--wanted", args.wanted, "--host", args.host, "--port", str(args.port)]
                       + (["--ask-above", str(args.ask_above)] if args.ask_above is not None else []))
        return
    inbox = Inbox(Path(args.wanted), ask_above=getattr(args, "ask_above", None))
    raise SystemExit({"list": cmd_list, "add": cmd_add, "convert": cmd_convert}[args.cmd](inbox, args))


if __name__ == "__main__":
    main()
