"""ingest-json: a Datalab/Marker JSON someone already has, without a Datalab call."""
from __future__ import annotations

import argparse
import json
import sqlite3

import pytest
import yaml

from papertrail.config import load_settings
from papertrail.pipeline import ingest_json, ingest_pdf

PAGE = {"block_type": "Page", "id": "/page/0/Page/0", "html": "", "children": [
    {"block_type": "SectionHeader", "id": "/page/0/SectionHeader/0", "html": "<h1>A test paper</h1>"},
    {"block_type": "Text", "id": "/page/0/Text/1", "html": "<p>We measure the band strength.</p>"},
    {"block_type": "SectionHeader", "id": "/page/0/SectionHeader/2", "html": "<h2>References</h2>"},
    {"block_type": "ListGroup", "id": "/page/0/ListGroup/3",
     "html": "<ul><li>Alpha, A. 2020, ApJ, 1, 2</li><li>Beta, B. 2021, AJ, 3, 4</li></ul>"},
]}


def _args(path, corpus, **kw):
    base = dict(json_file=path, corpus=str(corpus), doc_id="Test2020", title=None, authors=None,
                year=None, journal=None, fulltext_source="publisher_pdf")
    base.update(kw)
    return argparse.Namespace(**base)


def _corpus(tmp_path, src):
    corpus = tmp_path / "corpus"
    ingest_pdf.initialize_corpus(corpus, src)
    return corpus, load_settings(corpus, create_dirs=True)


@pytest.mark.parametrize("shape", ["api", "api_string", "marker"])
def test_both_shapes_ingest_alike(tmp_path, shape):
    if shape == "api":
        data = {"status": "complete", "page_count": 1, "json": {"children": [PAGE]}}
    elif shape == "api_string":
        data = {"status": "complete", "page_count": 1, "json": json.dumps({"children": [PAGE]})}
    else:
        data = {"block_type": "Document", "children": [PAGE], "metadata": {}}
    src = tmp_path / "paper.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    corpus, settings = _corpus(tmp_path, src)

    out = ingest_json.run(settings, _args(src, corpus))

    assert out["ref_count"] == 2 and out["page_count"] == 1
    stored = json.loads((settings.corpus.marker_dir() / "Test2020.json").read_text(encoding="utf-8"))
    assert stored["json"]["children"][0]["block_type"] == "Page"
    with sqlite3.connect(settings.sqlite_path) as db:
        text = db.execute("SELECT text FROM nodes WHERE doc_id='Test2020' AND block_type='paragraph'"
                          ).fetchall()
    assert ("We measure the band strength.",) in text
    entry = yaml.safe_load((corpus / "documents.yaml").read_text(encoding="utf-8"))["documents"][0]
    assert entry["title"] == "A test paper" and entry["fulltext_source"] == "publisher_pdf"
    manifest = json.loads((settings.data_dir / "ingest_manifest.json").read_text(encoding="utf-8"))
    assert manifest["Test2020"]["source_format"] == ("marker_json" if shape == "marker" else "datalab_json")


@pytest.mark.parametrize("bad", [
    "not json at all",
    json.dumps({"status": "failed", "error": "quota", "json": None}),
    json.dumps({"children": [{"block_type": "Text", "html": "<p>no pages</p>"}]}),
    json.dumps([1, 2, 3]),
])
def test_other_json_is_refused(tmp_path, bad):
    src = tmp_path / "x.json"
    src.write_text(bad, encoding="utf-8")
    corpus, settings = _corpus(tmp_path, src)
    with pytest.raises(ValueError, match="not a Datalab/Marker JSON"):
        ingest_json.run(settings, _args(src, corpus))
    assert not (settings.corpus.marker_dir() / "Test2020.json").exists()


def test_doc_id_is_required(tmp_path):
    with pytest.raises(SystemExit):
        ingest_json.build_arg_parser().parse_args(["x.json", "--corpus", "c",
                                                   "--fulltext-source", "publisher_pdf"])
    with pytest.raises(SystemExit):
        ingest_json.build_arg_parser().parse_args(["x.json", "--corpus", "c", "--doc-id", "D"])
