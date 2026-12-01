"""Reading order: gutters, bands, and paragraph assembly.

A page's columns are found from the whitespace that runs *between* them: a
vertical strip that no body row crosses. Rows are then classified as left /
right / full-width, full-width rows cut the page into bands, and each band is
read column by column. This is what keeps a two-column paper from being
interleaved line by line, the failure mode of plain ``page.get_text()``.

Nested gutters are found by recursion, so three-column layouts and narrow
sidebars also order correctly.
"""
from __future__ import annotations

import re

from .model import Paragraph, Row

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
SENT_END = tuple(".!?。！？:：;；")
SKIP_ROLES = ("header", "footer", "figure_text", "table_text", "rotated", "reference")
HEADING_RE = re.compile(
    r"^\s*(?P<num>(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?)|(?:[IVXLC]{1,6}\.)|(?:[A-Z]\.\d{1,2}))\s+(?P<rest>\S.*)$"
)
KEYWORD_HEADS = {
    "abstract", "摘要", "introduction", "引言", "绪论", "related work", "background",
    "method", "methods", "approach", "experiments", "results", "discussion",
    "conclusion", "conclusions", "结论", "references", "参考文献", "bibliography",
    "acknowledgments", "acknowledgements", "致谢", "appendix", "附录",
    "limitations", "future work",
}
MAX_COLUMNS = 4


def find_gutter(rows: list[Row], width: float) -> tuple[float, float] | None:
    """Locate the vertical strip separating two columns.

    Instead of requiring a strip that *no* row crosses (centred title lines and
    wide captions always cross it), candidate cut points are scored: rows fully
    left plus rows fully right, penalised by narrow rows that straddle the
    strip. The best cut wins, and the answer is rejected when either side has
    too little text, which is what keeps a one-column page single-column.
    """
    if len(rows) < 6:
        return None
    lo = min(r.x0 for r in rows)
    hi = max(r.x1 for r in rows)
    content = max(1.0, hi - lo)
    if content < 0.35 * width:
        return None
    narrow = [r for r in rows if r.width <= 0.62 * content]
    if len(narrow) < 6:
        return None
    strip = max(6.0, 0.012 * width)
    min_side = max(3, int(0.06 * len(rows)))
    best: tuple[float, tuple[float, float]] | None = None
    start, stop = int(lo + 0.15 * content), int(hi - 0.15 * content)
    for cut in range(start, stop):
        g0, g1 = cut, cut + strip
        left = 0
        right = 0
        for r in rows:
            if r.x1 <= g0 + 1:
                left += 1
            elif r.x0 >= g1 - 1:
                right += 1
        if left < min_side or right < min_side:
            continue
        # Rows much wider than half the content are title/abstract-style spans:
        # they legitimately cross the gutter and must not veto it. Only narrow
        # rows (real column lines) crossing the cut mean the cut is wrong.
        cross = sum(1 for r in narrow if r.x0 < g1 - 1 and r.x1 > g0 + 1 and r.width <= 0.45 * content)
        if cross > 0.10 * len(narrow):
            continue
        score = min(left, right) - 4.0 * cross
        if best is None or score > best[0]:
            best = (score, (float(g0), float(g1)))
    return best[1] if best else None


def _order_region(rows: list[Row], width: float, depth: int = 0) -> list[Row]:
    rows = [r for r in rows if r.role not in SKIP_ROLES and r.text.strip()]
    if len(rows) < 2:
        return sorted(rows, key=lambda r: (r.y0, r.x0))
    gutter = find_gutter(rows, width) if depth < MAX_COLUMNS else None
    if gutter is None:
        return sorted(rows, key=lambda r: (r.y0, r.x0))
    g0, g1 = gutter
    cut = (g0 + g1) / 2
    # A row is full-width only when it reaches past the gutter on *both* sides;
    # a column line that merely ends a couple of points into the gutter is still
    # that column's line (justified text does this all the time).
    left, right, full = [], [], []
    for r in rows:
        if r.x0 < g0 - 8 and r.x1 > g1 + 8:
            full.append(r)
        elif (r.x0 + r.x1) / 2 < cut:
            left.append(r)
        else:
            right.append(r)
    left_ids, right_ids = {id(r) for r in left}, {id(r) for r in right}
    full_ids = {id(r) for r in full}

    # full-width rows split the page into bands; each band is read L then R
    bands: list[list[Row]] = [[]]
    for r in sorted(rows, key=lambda r: r.y0):
        if id(r) in full_ids:
            bands.append([r])
            bands.append([])
        else:
            bands[-1].append(r)
    bands = [b for b in bands if b]

    ordered: list[Row] = []
    for bi, band in enumerate(bands):
        if len(band) == 1:
            band[0].band = bi
            ordered.append(band[0])
            continue
        l_rows = [r for r in band if id(r) in left_ids]
        r_rows = [r for r in band if id(r) in right_ids]
        f_rows = [r for r in band if id(r) in full_ids]
        parts = []
        if l_rows:
            parts.append(_order_region(l_rows, width, depth + 1))
        if r_rows:
            parts.append(_order_region(r_rows, width, depth + 1))
        if f_rows:
            parts.append(sorted(f_rows, key=lambda r: (r.y0, r.x0)))
        for ci, part in enumerate(parts):
            for r in part:
                r.column = ci
                r.band = bi
                r.meta["depth"] = depth
                ordered.append(r)
    return ordered


def _enforce_columns(ordered: list[Row], width: float) -> list[Row]:
    """Final guard: inside a band, rows that start in distinct x-clusters are read
    cluster by cluster, not interleaved by y.

    The gutter split above already does this when it succeeds; this pass catches
    the cases where a band ends up mixed (short columns, coincident headings) and
    costs one pass over the page.
    """
    out: list[Row] = []
    i = 0
    while i < len(ordered):
        band = ordered[i].band
        j = i
        while j < len(ordered) and ordered[j].band == band:
            j += 1
        seg = ordered[i:j]
        if len(seg) >= 4:
            xs = sorted({round(r.x0, 1) for r in seg})
            clusters: list[list[float]] = []
            for x in xs:
                if clusters and x - clusters[-1][-1] <= 12.0:
                    clusters[-1].append(x)
                else:
                    clusters.append([x])
            clusters = [c for c in clusters if sum(1 for r in seg if c[0] - 12 <= r.x0 <= c[-1] + 12) >= 2]
            if len(clusters) >= 2:
                def cidx(r: Row) -> int:
                    for k, c in enumerate(clusters):
                        if c[0] - 12 <= r.x0 <= c[-1] + 12:
                            return k
                    return len(clusters)

                ids = [cidx(r) for r in seg]
                # Only rescue genuinely interleaved bands (A B A B): a band that
                # already reads cluster by cluster is left untouched, because a
                # centred heading or a wide caption also forms its own cluster.
                switches = sum(1 for a, b in zip(ids, ids[1:]) if a != b)
                if switches >= 3:
                    seg = sorted(seg, key=lambda r: (cidx(r), r.y0, r.x0))
                    for r in seg:
                        r.column = cidx(r)
        out.extend(seg)
        i = j
    return out


def order_rows(rows: list[Row], width: float, line_height: float) -> list[Row]:
    ordered = _enforce_columns(_order_region(rows, width), width)
    for i, r in enumerate(ordered):
        r.meta["order"] = i
    return ordered


def _h_overlap(a: Row, b: Row) -> float:
    return max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))


def _joiner(prev: str, cur: str) -> str:
    if prev.endswith("-") and len(prev) > 1 and prev[-2].isalpha():
        if cur[:1].islower():
            return ""
        return " "
    if prev and cur and CJK.match(prev[-1]) and CJK.match(cur[0]):
        return ""
    return " "


def build_paragraphs(ordered: list[Row], body_size: float, line_height: float) -> list[Paragraph]:
    """Group ordered rows into paragraphs, keeping every source row."""
    paras: list[Paragraph] = []
    cur: list[Row] = []
    page = None
    counter = 0

    def flush():
        nonlocal cur, counter
        if not cur:
            return
        text = cur[0].text
        for r in cur[1:]:
            text += _joiner(text, r.text) + r.text
        bbox = (min(r.x0 for r in cur), min(r.y0 for r in cur), max(r.x1 for r in cur), max(r.y1 for r in cur))
        counter += 1
        para = Paragraph(pid=f"p{cur[0].page:02d}-b{counter:03d}", page_start=cur[0].page,
                         page_end=cur[-1].page, bbox=bbox,
                         text=re.sub(r"\s+", " ", text).strip(), rows=list(cur),
                         role=cur[0].role if cur[0].role != "body" else "body")
        for r in cur:
            r.pid = para.pid
        paras.append(para)
        cur = []

    for row in ordered:
        if row.role in SKIP_ROLES:
            continue
        if page is not None and row.page != page:
            flush()
        if not cur:
            cur, page = [row], row.page
            continue
        prev = cur[-1]
        gap = row.y0 - prev.y1
        overlap = _h_overlap(prev, row)
        same_col = overlap > 0.55 * min(prev.width, row.width) or abs(row.x0 - prev.x0) <= 0.8 * line_height
        tight = gap <= 0.85 * line_height
        indented = abs(row.x0 - prev.x0) <= max(6.0, 1.6 * line_height)
        size_ok = abs(row.size - prev.size) <= max(0.8, 0.12 * body_size)
        role_ok = row.role == prev.role
        end_stop = prev.text.rstrip().endswith(SENT_END)
        prev_short = prev.x1 < row.x1 - 3 * line_height
        keep = (
            role_ok and size_ok and row.page == prev.page and same_col
            and ((tight and not (end_stop and gap > 0.45 * line_height and not prev_short))
                 or gap <= 0.45 * line_height)
            and (indented or prev_short)
        )
        if keep:
            cur.append(row)
        else:
            flush()
            cur = [row]
        page = row.page
    flush()
    return paras


def link_cross_page(paras: list[Paragraph]) -> list[dict]:
    """Mark paragraphs that continue onto the next page without a sentence end."""
    links: list[dict] = []
    by_page: dict[int, list[Paragraph]] = {}
    for p in paras:
        by_page.setdefault(p.page_start, []).append(p)
    pages = sorted(by_page)
    for i, pno in enumerate(pages[:-1]):
        tail = by_page[pno][-1]
        head = by_page[pages[i + 1]][0]
        tail_text = tail.text.rstrip()
        if not tail_text or tail_text.endswith(SENT_END):
            continue
        if head.text[:1].islower() or head.text[:1] in ",;)]":
            head.continued_from = tail.pid
            links.append({"from": tail.pid, "to": head.pid, "page": pages[i + 1],
                          "evidence": {"tail_bbox": [round(v, 2) for v in tail.bbox],
                                       "head_bbox": [round(v, 2) for v in head.bbox]}})
    return links
