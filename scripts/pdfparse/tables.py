"""Table extraction on top of PyMuPDF's table finder, plus cross-page stitching.

Output keeps the grid *and* the geometry: every cell carries its page-space
bbox and its row/column span, so a value in a results table can be pointed at
in the original PDF instead of being an unanchored string.
"""
from __future__ import annotations

import re

from .model import Row, Table

CAPTION_TABLE_RE = re.compile(r"^\s*(Table|TABLE|表)\s*(\d{1,3})", re.IGNORECASE)


def _cell_bboxes(tab) -> list[list]:
    """Return the grid of cell boxes (None where the cell is merged/absent)."""
    cells = getattr(tab, "cells", None)
    if not cells:
        return []
    n_rows, n_cols = tab.row_count, tab.col_count
    grid: list[list] = [[None] * n_cols for _ in range(n_rows)]
    for idx, box in enumerate(cells):
        r, c = divmod(idx, n_cols)
        if r < n_rows:
            grid[r][c] = box
    return grid


def _spans(grid_boxes: list[list]) -> dict[tuple[int, int], tuple[int, int, int, int]]:
    """Map each grid position to (r0, r1, c0, c1) of the merged block it belongs to."""
    lookup: dict[tuple[float, float, float, float], list[tuple[int, int]]] = {}
    for r, row in enumerate(grid_boxes):
        for c, box in enumerate(row):
            if box is not None:
                lookup.setdefault(tuple(round(v, 1) for v in box), []).append((r, c))
    out: dict[tuple[int, int], tuple[int, int, int, int]] = {}
    for positions in lookup.values():
        rs = [p[0] for p in positions]
        cs = [p[1] for p in positions]
        span = (min(rs), max(rs), min(cs), max(cs))
        for p in positions:
            out[p] = span
    return out


def extract_tables(page, pno: int, rows: list[Row], page_h: float) -> list[Table]:
    try:
        finder = page.find_tables()
        found = list(getattr(finder, "tables", []) or [])
    except Exception:
        return []

    tables: list[Table] = []
    for k, tab in enumerate(found):
        try:
            grid = tab.extract()
        except Exception:
            continue
        if not grid:
            continue
        n_rows = len(grid)
        n_cols = max((len(r) for r in grid), default=0)
        if n_rows < 2 or n_cols < 2:
            continue
        grid = [[("" if v is None else str(v)).replace("\n", " ").strip() for v in r] for r in grid]
        boxes = _cell_bboxes(tab)
        spans = _spans(boxes) if boxes else {}
        cells = []
        for r_i, r in enumerate(grid):
            for c_i, val in enumerate(r):
                box = boxes[r_i][c_i] if boxes and r_i < len(boxes) and c_i < len(boxes[r_i]) else None
                if box is None and not val:
                    continue
                span = spans.get((r_i, c_i), (r_i, r_i, c_i, c_i))
                if box is None:
                    continue  # merged continuation: the anchor cell carries the text
                cells.append(
                    {
                        "row": span[0],
                        "rowspan": span[1] - span[0] + 1,
                        "col": span[2],
                        "colspan": span[3] - span[2] + 1,
                        "bbox": [round(float(v), 2) for v in box],
                        "text": val,
                    }
                )
        bbox = tuple(tab.bbox)
        page_w = page.rect.width
        page_h = page.rect.height
        # A block that fills most of a page is a layout column (typically a
        # reference list), not a data table; treating it as one would hide the
        # text from the body and from reference extraction.
        if (bbox[3] - bbox[1]) > 0.55 * page_h and n_rows > 15:
            continue
        if (bbox[2] - bbox[0]) > 0.95 * page_w and (bbox[3] - bbox[1]) > 0.4 * page_h:
            continue
        tables.append(
            Table(
                tid=f"p{pno:02d}-t{k + 1:02d}",
                page=pno,
                bbox=bbox,
                n_rows=n_rows,
                n_cols=n_cols,
                grid=grid,
                cells=cells,
                method="pymupdf.find_tables",
            )
        )
    return tables


def stitch_continuations(tables: list[Table], page_heights: dict[int, float]) -> list[dict]:
    """Link a table continuing at the top of a page to the previous page's table."""
    links: list[dict] = []
    by_page: dict[int, list[Table]] = {}
    for t in tables:
        by_page.setdefault(t.page, []).append(t)
    pages = sorted(by_page)
    for prev, nxt in zip(pages, pages[1:]):
        if not by_page[prev] or not by_page[nxt]:
            continue
        t_prev = max(by_page[prev], key=lambda t: t.bbox[3])
        t_next = min(by_page[nxt], key=lambda t: t.bbox[1])
        if nxt != prev + 1:
            continue
        at_top = t_next.bbox[1] < 0.22 * page_heights.get(nxt, 800)
        similar_cols = abs(t_prev.n_cols - t_next.n_cols) <= 1
        header_match = False
        if t_prev.grid and t_next.grid:
            header_match = [c.lower() for c in t_prev.grid[0]] == [c.lower() for c in t_next.grid[0]]
        if at_top and similar_cols and (header_match or len(t_next.grid) <= 3):
            t_next.continued_from = t_prev.tid
            links.append({"table": t_next.tid, "continued_from": t_prev.tid, "page": nxt})
    return links


def merged_markdown(tables: list[Table]) -> dict[str, str]:
    """Markdown for each continuation chain, keyed by its first table id."""
    by_id = {t.tid: t for t in tables}
    chains: dict[str, list[Table]] = {}
    for t in tables:
        root = t
        seen = set()
        while root.continued_from and root.continued_from in by_id and root.tid not in seen:
            seen.add(root.tid)
            root = by_id[root.continued_from]
        chains.setdefault(root.tid, []).append(t)
    out = {}
    for root, group in chains.items():
        if len(group) == 1:
            continue
        parts = []
        for i, t in enumerate(sorted(group, key=lambda x: x.page)):
            md = t.to_markdown()
            if i > 0 and t.grid:
                md = "\n".join(md.splitlines()[:1] + md.splitlines()[2:])  # drop repeated header
            parts.append(f"<!-- page {t.page} -->\n{md}")
        out[root] = "\n\n".join(parts)
    return out
