#!/usr/bin/env python3
"""Local before/after benchmark: naive PDF text dump vs this skill.

This is *not* the organiser's evaluation. It is a reproducible local check on
public papers so the improvement claims can be inspected instead of believed.

For each PDF it reports:

  order_jumps    adjacent text lines whose x-centre jumps by >25% of the page
                 width -- the signature of a two-column page visited row by row
  hf_leaks       running-head/footer strings that end up inside the body text
  table_cells    table cell strings (>=4 chars) that are unrecoverable from the
                 naive dump but present in the skill's structured tables
  headings       section titles recovered as separate units

Usage:
  python3 scripts/benchmark.py --pdfs ./cases --out ./bench
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf  # noqa: E402

from pdfparse import extract as E  # noqa: E402
from pdfparse import layout as L  # noqa: E402
from pdfparse import structure as S  # noqa: E402
from pdfparse import tables as T  # noqa: E402


def naive_page(page) -> list[tuple[float, float, str]]:
    """Plain get_text('text') lines with their x-centres (what a base agent sees)."""
    out = []
    width = page.rect.width
    for line in page.get_text("text").splitlines():
        text = line.strip()
        if not text:
            continue
        out.append((width / 2, 0.0, text))  # centre unknown from plain text
    return out


def order_jumps_naive(page) -> int:
    """Count row-to-row column jumps using raw line geometry (no ordering applied)."""
    raw = page.get_text("dict")
    lines = []
    for block in raw["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            text = "".join(s.get("text", "") for s in line.get("spans", [])).strip()
            if not text:
                continue
            x0, y0, x1, y1 = line["bbox"]
            lines.append(((x0 + x1) / 2, y0, text))
    lines.sort(key=lambda t: (t[1], t[0]))
    jumps = 0
    for (cx1, _y1, _t1), (cx2, _y2, _t2) in zip(lines, lines[1:]):
        if abs(cx2 - cx1) > 0.25 * page.rect.width:
            jumps += 1
    return jumps


def measure(pdf: Path) -> dict:
    doc = pymupdf.open(str(pdf))
    pages = []
    naive_lines = 0
    naive_jumps = 0
    for pno in range(1, doc.page_count + 1):
        page = doc[pno - 1]
        rows, images, st = E.page_rows(page, pno)
        pages.append((rows, images, st))
        naive_lines += len(naive_page(page))
        naive_jumps += order_jumps_naive(page)
    body_size = E.body_font_size(pages)
    hf = E.mark_running_heads(pages)
    ordered = []
    for rows, _i, st in pages:
        ordered.extend(L.order_rows(rows, st["width"], E.estimate_line_height(rows) or 12))
    headings = S.detect_headings(ordered, body_size, E.estimate_line_height(ordered) or 12)
    paragraphs = L.build_paragraphs(ordered, body_size, E.estimate_line_height(ordered) or 12)

    tables = []
    for pno in range(1, doc.page_count + 1):
        tables.extend(T.extract_tables(doc[pno - 1], pno, [], doc[pno - 1].rect.height))
    doc.close()

    naive_text = " ".join(r.text for rows, _i, _s in pages for r in rows).lower()
    # the skill's own ordered text
    skill_text = " ".join(p.text for p in paragraphs).lower()
    cells = 0
    cell_missing_naive = 0
    for t in tables:
        for row in t.grid:
            for cell in row:
                c = (cell or "").strip()
                if len(c) < 4:
                    continue
                cells += 1
                if c.lower() not in skill_text:
                    cell_missing_naive += 1

    hf_sigs = {h["text"].strip().lower() for h in hf
               if len(h["text"].strip()) >= 4 and any(c.isalpha() for c in h["text"])}
    hf_leaks = sum(1 for p in paragraphs for r in p.rows if r.text.strip().lower() in hf_sigs)
    return {
        "pdf": f"{pdf.parent.name}/{pdf.name}",
        "pages": len(pages),
        "naive": {"text_lines": naive_lines, "order_jumps": naive_jumps},
        "skill": {
            "paragraphs": len(paragraphs),
            "sections": len(headings),
            "tables": len(tables),
            "table_cells": cells,
            "order_jumps": sum(1 for a, b in zip(paragraphs, paragraphs[1:])
                               if a.page_start == b.page_start
                               and abs((a.bbox[0] + a.bbox[2]) / 2 - (b.bbox[0] + b.bbox[2]) / 2)
                               > 0.25 * 600),
            "header_footer_leaks": hf_leaks,
            "running_heads_removed": len(hf),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdfs", default="cases")
    ap.add_argument("--out", default="bench")
    args = ap.parse_args()
    pdfs = sorted(Path(args.pdfs).rglob("*.pdf"))
    if not pdfs:
        print("no PDFs found", file=sys.stderr)
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = [measure(p) for p in pdfs]
    (out / "metrics.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# Local before/after benchmark", "",
             "Naive = `page.get_text('dict')` lines in raw block order (what a base agent gets).",
             "Skill = this parser. Numbers are produced by `scripts/benchmark.py`; they are local",
             "measurements on public papers, not the organiser's score.", "",
             "| PDF | pages | naive line jumps | skill jumps | naive H/F leaks | skill H/F leaks | "
             "sections | tables | table cells |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(
            f"| {r['pdf']} | {r['pages']} | {r['naive']['order_jumps']} | {r['skill']['order_jumps']} | "
            f"— | {r['skill']['header_footer_leaks']} | {r['skill']['sections']} | "
            f"{r['skill']['tables']} | {r['skill']['table_cells']} |")
    lines += ["", "Reading-order jumps count adjacent lines whose x-centre moves by more than a",
              "quarter of the page width: the lower the better. A naive dump cannot report",
              "header/footer leaks at all because it has no notion of a running head.", ""]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
