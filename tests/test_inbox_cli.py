"""`papertrail inbox list|add|convert`: the terminal side of the inbox."""
import argparse
import json

from papertrail import inbox_cli
from papertrail.cli import _SUBCOMMANDS

from test_inbox import PAPERS, corpus, inbox_for, make_epub, make_pdf, needs_pdftotext  # noqa: F401

SMITH_DOI = "doi:10.1051/0004-6361/201900001"


def run(fn, box, ask=None, **kw):
    lines = []
    defaults = dict(missing=False, files=[], key=None, force=False, replace=False, remove=False,
                    yes=False, wanted="w.json")
    args = argparse.Namespace(**{**defaults, **kw})
    extra = {"ask": ask} if ask else {}
    code = fn(box, args, out=lines.append, **extra)
    return code, "\n".join(lines)


def save(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_registered():
    assert _SUBCOMMANDS["inbox"][0] == "papertrail.inbox_cli"


def test_list_shows_links_for_missing_papers(tmp_path, corpus):
    papers = [dict(PAPERS[0], links={"publisher": "https://doi.org/10.1051/x"})] + PAPERS[1:]
    box, _ = inbox_for(tmp_path, corpus, papers=papers)
    code, out = run(inbox_cli.cmd_list, box)
    assert code == 0
    assert out.splitlines()[0] == "2 missing · 1 needs an id · 1 converted"
    assert "publisher: https://doi.org/10.1051/x" in out
    assert "[arXiv only]" in out
    code, out = run(inbox_cli.cmd_list, box, missing=True)
    assert "Old2010" not in out and "Smith2020" in out


def test_add_matches_files_to_papers_without_a_key(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    a = save(tmp_path, "download (1).epub", make_epub(tmp_path, f"Telluric lines. {SMITH_DOI}"))
    code, out = run(inbox_cli.cmd_add, box, files=[str(a)])
    assert code == 0, out
    assert "→ Smith2020: saved as 2020A+A...600A...1S.epub (DOI found)" in out
    assert box.status("Smith2020") == "received" and a.exists()


@needs_pdftotext
def test_add_arxiv_only_paper_by_its_arxiv_id(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    f = save(tmp_path, "2507.06357v1.pdf", make_pdf("arXiv:2507.06357v1 [astro-ph.SR] 9 Jul 2025 Something"))
    code, out = run(inbox_cli.cmd_add, box, files=[str(f)], remove=True)
    assert code == 0 and "→ Li2025" in out
    assert not f.exists()                       # --remove


def test_title_only_match_is_suggested_not_saved(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    f = save(tmp_path, "x.epub", make_epub(tmp_path, "Telluric Lines in the Near-Infrared"))
    code, out = run(inbox_cli.cmd_add, box, files=[str(f)])
    assert code == 1
    assert "probably Smith2020" in out and "--key Smith2020 --force" in out
    assert box.status("Smith2020") == "missing"
    code, out = run(inbox_cli.cmd_add, box, files=[str(f)], key="Smith2020", force=True)
    assert code == 0 and box.status("Smith2020") == "received"


@needs_pdftotext
def test_arxiv_preprint_of_a_published_paper_is_refused(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    f = save(tmp_path, "p.pdf", make_pdf("arXiv:2001.01234v2 [astro-ph.EP] 3 Jan 2020 Telluric lines in the near infrared"))
    code, out = run(inbox_cli.cmd_add, box, files=[str(f)])
    assert code == 1 and "✗ p.pdf → Smith2020: this is an arXiv preprint" in out


def test_unrelated_and_non_pdf_files(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    a = save(tmp_path, "a.epub", make_epub(tmp_path, "A paper about galaxies"))
    b = save(tmp_path, "b.html", b"<html>login</html>")
    code, out = run(inbox_cli.cmd_add, box, files=[str(a), str(b), str(tmp_path / "nope.pdf")])
    assert code == 1
    assert "a.epub: matches no wanted paper" in out
    assert "b.html: matches no wanted paper (not a PDF or EPUB file)" in out
    assert "nope.pdf: no such file" in out


def test_received_paper_needs_replace(tmp_path, corpus):
    box, _ = inbox_for(tmp_path, corpus)
    f = save(tmp_path, "a.epub", make_epub(tmp_path, SMITH_DOI))
    run(inbox_cli.cmd_add, box, files=[str(f)])
    code, out = run(inbox_cli.cmd_add, box, files=[str(f)])
    assert code == 1 and "already received" in out
    code, out = run(inbox_cli.cmd_add, box, files=[str(f)], replace=True)
    assert code == 0


def test_convert_asks_above_the_threshold(tmp_path, corpus):
    box, calls = inbox_for(tmp_path, corpus, ask_above=0)
    run(inbox_cli.cmd_add, box, files=[str(save(tmp_path, "a.epub", make_epub(tmp_path, SMITH_DOI)))])
    code, out = run(inbox_cli.cmd_convert, box, ask=lambda q: "n")
    assert code == 1 and "Nothing converted" in out and calls == []
    code, out = run(inbox_cli.cmd_convert, box, ask=lambda q: "y")
    assert code == 0 and "done     Smith2020: converted" in out and "Done: 1 converted, 0 failed." in out
    assert len(calls) == 1


def test_convert_yes_skips_the_question(tmp_path, corpus):
    box, calls = inbox_for(tmp_path, corpus, ask_above=0)
    run(inbox_cli.cmd_add, box, files=[str(save(tmp_path, "a.epub", make_epub(tmp_path, SMITH_DOI)))])
    code, out = run(inbox_cli.cmd_convert, box, ask=lambda q: 1 / 0, yes=True)
    assert code == 0 and len(calls) == 1


def test_convert_with_nothing_received(tmp_path, corpus):
    box, calls = inbox_for(tmp_path, corpus)
    code, out = run(inbox_cli.cmd_convert, box)
    assert code == 0 and "Nothing to convert" in out


def test_bare_wanted_flag_still_serves(monkeypatch, tmp_path):
    called = []
    from papertrail.web import inbox_app
    monkeypatch.setattr(inbox_app, "main", lambda argv: called.append(argv))
    inbox_cli.main(["--wanted", "w.json", "--port", "9000"])
    assert called == [["--wanted", "w.json", "--host", "127.0.0.1", "--port", "9000"]]
