#!/usr/bin/env python3
"""Build the retrieval index used by the SQL stage (paper Table 11).

Turns a directory of documentation HTML pages into ``<index_dir>/chunks.jsonl``: one JSON
object per heading-level section, ``{id, page, section, text}``.

    python scripts/build_doc_index.py --html-dir docs/sqlite --out retrieval
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SKIP_SECTIONS = {"", "see also", "index", "search", "copyright", "navigation"}
MAX_CHUNK_CHARS = 1800


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def split_oversize(text: str, limit: int = MAX_CHUNK_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.;])\s+", text):
        if current and len(current) + len(sentence) > limit:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current)
    return parts


def chunk_page(path: Path) -> list[dict]:
    """Split one page on <h2>/<h3> headings; falls back to paragraphs without bs4."""
    chunks: list[dict] = []
    try:
        from bs4 import BeautifulSoup  # optional dependency
    except Exception:
        text = clean(re.sub(r"<[^>]+>", " ", path.read_text(encoding="utf-8", errors="ignore")))
        chunks.append({"id": f"{path.stem}-0", "page": path.stem, "section": "", "text": text[:MAX_CHUNK_CHARS]})
        return chunks

    soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
    section = soup.find("h1")
    title = clean(section.get_text()) if section and section.get_text() else path.stem
    buffer: list[str] = []

    def flush(current_section: str) -> None:
        body = clean(" ".join(buffer))
        buffer.clear()
        if not body or current_section.lower() in SKIP_SECTIONS:
            return
        for part in split_oversize(body):
            chunks.append(
                {
                    "id": f"{path.stem}-{len(chunks)}",
                    "page": title,
                    "section": current_section,
                    "text": part,
                }
            )

    current = title
    for node in soup.find_all(["h2", "h3", "p", "li", "pre", "td"]):
        if node.name in {"h2", "h3"}:
            flush(current)
            current = clean(node.get_text())
        else:
            buffer.append(node.get_text(" "))
    flush(current)
    return chunks


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--html-dir", required=True, help="directory of documentation .html files")
    parser.add_argument("--out", default="retrieval", help="output directory for chunks.jsonl")
    args = parser.parse_args()

    html_dir = Path(args.html_dir)
    pages = sorted(html_dir.glob("*.html"))
    if not pages:
        raise SystemExit(f"no .html files in {html_dir}")

    all_chunks: list[dict] = []
    for page in pages:
        all_chunks.extend(chunk_page(page))

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "chunks.jsonl"
    with target.open("w", encoding="utf-8") as handle:
        for chunk in all_chunks:
            handle.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    print(json.dumps({"pages": len(pages), "chunks": len(all_chunks), "written": str(target)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
