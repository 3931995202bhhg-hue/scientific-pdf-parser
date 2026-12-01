#!/usr/bin/env python3
"""Build a tiny two-column, two-page sample PDF used by the self-check.

Keeping the fixture generated instead of shipping a binary PDF makes the
example reproducible and keeps the skill bundle small (text files only).

Usage:  python3 examples/make_sample_pdf.py examples/paper.pdf
"""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

LEFT_X, RIGHT_X = 72, 320
COL_W = 220


def add_paragraph(page, x, y, text, size=9.5, width=COL_W):
    rect = pymupdf.Rect(x, y, x + width, y + 200)
    page.insert_textbox(rect, text, fontsize=size, fontname="helv", align=0)
    return y + 14 * (1 + len(text) // 46)


def main(out: str) -> int:
    doc = pymupdf.open()
    p1 = doc.new_page(width=612, height=792)

    p1.insert_textbox(pymupdf.Rect(100, 55, 512, 100), "A Two-Column Sample Paper",
                      fontsize=18, fontname="hebo", align=1)
    p1.insert_textbox(pymupdf.Rect(120, 96, 492, 120), "A. Author, B. Author  -  Example Institute",
                      fontsize=10, fontname="helv", align=1)
    p1.insert_textbox(pymupdf.Rect(72, 130, 540, 220),
                      "Abstract. This sample exists only so the parser can be exercised end to end. "
                      "It has two columns, a numbered section, a table with a caption, and one equation.",
                      fontsize=9.5, fontname="helv")
    p1.draw_line(pymupdf.Point(72, 226), pymupdf.Point(540, 226))

    p1.insert_textbox(pymupdf.Rect(LEFT_X, 240, LEFT_X + COL_W, 270), "1  Introduction",
                      fontsize=11, fontname="hebo")
    add_paragraph(p1, LEFT_X, 276,
                  "Left column text that must be read before the right column. The sentence continues "
                  "across the gutter so a naive row-by-row reader produces word salad here.")
    p1.insert_textbox(pymupdf.Rect(RIGHT_X, 240, RIGHT_X + COL_W, 270), "2  Method",
                      fontsize=11, fontname="hebo")
    add_paragraph(p1, RIGHT_X, 276,
                  "Right column text. It follows the left column in reading order, not interleaved with it.")

    # a table with a caption
    tx, ty = LEFT_X, 400
    cells = [["Model", "Accuracy", "Params"],
             ["Baseline", "78.7", "110M"],
             ["Ours", "84.2", "340M"]]
    for r, row in enumerate(cells):
        for c, val in enumerate(row):
            p1.insert_text((tx + c * 74, ty + r * 18), val, fontsize=9.5, fontname="helv")
    p1.draw_line(pymupdf.Point(tx, ty - 6), pymupdf.Point(tx + 220, ty - 6))
    p1.draw_line(pymupdf.Point(tx, ty + 48), pymupdf.Point(tx + 220, ty + 48))
    p1.insert_text((tx, ty + 64), "Table 1: Example results reported by the sample paper.",
                   fontsize=8.5, fontname="helv")

    p2 = doc.new_page(width=612, height=792)
    p2.insert_textbox(pymupdf.Rect(LEFT_X, 80, LEFT_X + COL_W, 110), "3  Results",
                      fontsize=11, fontname="hebo")
    add_paragraph(p2, LEFT_X, 116, "The second page repeats the layout so cross-page handling is exercised.")
    p2.insert_textbox(pymupdf.Rect(LEFT_X, 200, LEFT_X + 300, 230), "References",
                      fontsize=11, fontname="hebo")
    p2.insert_textbox(pymupdf.Rect(LEFT_X, 232, LEFT_X + 460, 300),
                      "[1] A. Author. A cited paper. In Proceedings of Examples, 2024.\n"
                      "[2] B. Author. Another cited paper. Journal of Samples, 2023.",
                      fontsize=9, fontname="helv")

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    doc.close()
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "examples/paper.pdf"))
