"""Ingest a Datalab/Marker JSON someone already has: sections + index, no Datalab call.

Two shapes are accepted:
- a Datalab API response ({"status": ..., "page_count": ..., "json": {...} or "<json string>"}),
  the same object `ingest-pdf` stores;
- Marker's local `--output_format json` output: a bare {"block_type": "Document", "children": [...]}.
Either way the document's children must be Page blocks. Anything else is refused.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..config import load_settings
from . import sections
from .ingest_pdf import (_SAFE_DOC_ID, _atomic_json, _atomic_rebuild_index, _first_heading,
                         _upsert_document, initialize_corpus, sha256_of)


def load_marker_json(path: Path) -> tuple[dict, str]:
    """(Datalab-shaped result {"json": document, "page_count": n, ...}, source format)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f"not a Datalab/Marker JSON (does not parse: {e}): {path}") from None
    if isinstance(data, dict) and "json" in data:
        doc, fmt, result = data["json"], "datalab_json", dict(data)
        if isinstance(doc, str):
            try:
                doc = json.loads(doc)
            except json.JSONDecodeError:
                doc = None
    elif isinstance(data, dict) and "children" in data:
        doc, fmt, result = data, "marker_json", {}
    else:
        doc, fmt, result = None, "", {}
    pages = doc.get("children") if isinstance(doc, dict) else None
    if not pages or not all(isinstance(p, dict) and p.get("block_type") == "Page" for p in pages):
        why = (f"Datalab status {data.get('status')!r}, error {data.get('error')!r}"
               if isinstance(data, dict) and data.get("error") else "no document of Page blocks")
        raise ValueError(f"not a Datalab/Marker JSON ({why}): {path}")
    result["json"] = doc
    result.setdefault("page_count", len(pages))
    if result["page_count"] is None:
        result["page_count"] = len(pages)
    return result, fmt


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ingest an existing Datalab/Marker JSON (no Datalab call), build sections, "
                    "and refresh the index.")
    parser.add_argument("json_file", type=Path)
    parser.add_argument("--corpus", required=True, metavar="PATH")
    parser.add_argument("--init-corpus", action="store_true",
                        help="create a minimal corpus.yaml when it is missing")
    parser.add_argument("--corpus-title",
                        help="browser title for a corpus created by --init-corpus")
    parser.add_argument("--doc-id", required=True,
                        help="the paper's id in the corpus (an ADS bibcode, or doi-<doi>)")
    parser.add_argument("--title")
    parser.add_argument("--authors", nargs="+")
    parser.add_argument("--year", type=int)
    parser.add_argument("--journal")
    parser.add_argument("--fulltext-source", required=True,
                        help="what the JSON was made from, e.g. publisher_pdf or author_draft")
    return parser


def run(settings, args) -> dict:
    src = args.json_file.resolve()
    if not src.is_file():
        raise ValueError(f"not a readable file: {src}")
    doc_id = args.doc_id
    if not _SAFE_DOC_ID.fullmatch(doc_id):
        raise ValueError("doc_id may contain only letters, digits, '.', '_', '+', and '-'")
    result, fmt = load_marker_json(src)

    marker_path = settings.corpus.marker_dir() / f"{doc_id}.json"
    manifest_path = settings.data_dir / "ingest_manifest.json"
    manifest = (json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest_path.exists() else {})
    print(f"JSON: ingesting {src.name} ({fmt})")
    _atomic_json(marker_path, result)
    manifest[doc_id] = {
        "status": "complete",
        "source_format": fmt,
        "page_count": result.get("page_count"),
        "parse_quality_score": result.get("parse_quality_score"),
        "sha256_of_source": sha256_of(src),
    }
    _atomic_json(manifest_path, manifest)

    _upsert_document(settings, doc_id, result, args,
                     defaults={"title": _first_heading(result["json"])})
    stats = sections.process_one(settings, doc_id, marker_path)
    _atomic_rebuild_index(settings)
    print(f"Ready: {doc_id} — {stats['node_count']} nodes, {stats['ref_count']} references")
    return {"doc_id": doc_id, "marker_path": marker_path, **stats}


def main(argv=None) -> None:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if args.corpus_title and not args.init_corpus:
        parser.error("--corpus-title requires --init-corpus")
    if args.init_corpus:
        initialize_corpus(Path(args.corpus), args.json_file, args.corpus_title)
    settings = load_settings(args.corpus, create_dirs=True)
    run(settings, args)


if __name__ == "__main__":
    main()
