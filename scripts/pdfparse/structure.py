"""Document structure: front matter, sections, captions, figures, tables
association, references, equations and footnotes.

Everything here is evidence-preserving: a structure item never replaces the
text it came from, it points at rows (page + bbox) that are also emitted in
the paragraph list.
"""
from __future__ import annotations

import re
from collections import Counter

from .layout import HEADING_RE, KEYWORD_HEADS
from .model import Equation, Figure, Row, Section, Table

CAPTION_RE = re.compile(
    r"^\s*(?P<kind>Figure|Fig\.|FIGURE|Table|TABLE|Scheme|Algorithm|图|表)\s*"
    r"(?P<num>\d{1,3})(?P<sep>[.:：\s]|$)",
    re.IGNORECASE,
)
REF_HEAD_RE = re.compile(r"^\s*(references|bibliography|works cited|参考文献|引用文献)\s*[:.]?\s*$", re.IGNORECASE)
EQ_LABEL_RE = re.compile(r"\(\s*(\d{1,3}[a-z]?(?:\.\d{1,3})?)\s*\)\s*$")
MATH_CHARS = set("=∑∏∫√±×÷≤≥≠≈∞αβγδεζηθικλμνξπρστυφχψωΓΔΘΛΞΠΣΦΨΩ∂∇∈∉⊂⊃∪∩→←↔⟶⟵⋅∘⊗⊕")
FOOTNOTE_START = re.compile(r"^\s*(?:[\*\u2020\u2021\u00a7\u00b6]|\d{1,2})\s+\S")
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
KEYWORD_RE = re.compile(r"^\s*(keywords?|index terms|关键词)\s*[:：]", re.IGNORECASE)
AFFIL_RE = re.compile(r"@|universit|institut|laborator|college|school of|google|microsoft|research|inc\.|ltd", re.IGNORECASE)
NOT_HEADING_ROLES = {"title", "authors", "affiliation", "caption", "table_text", "figure_text",
                     "rotated", "header", "footer", "footnote"}


def is_caption_row(row: Row) -> bool:
    return bool(CAPTION_RE.match(row.text.strip()))


def caption_label(row: Row) -> tuple[str, str]:
    m = CAPTION_RE.match(row.text.strip())
    if not m:
        return "", ""
    kind = m.group("kind").lower()
    kind = "table" if kind in ("table", "表") else "figure"
    return kind, m.group("num")


# --------------------------------------------------------------------------- front matter
def detect_front_matter(rows: list[Row], body_size: float) -> dict:
    """Mark title/author/affiliation rows on page 1 and return their text."""
    page1 = [r for r in rows if r.page == min(x.page for x in rows)]
    out: dict = {"title": "", "authors": "", "affiliations": [], "abstract": "", "keywords": [], "doi": ""}
    big = [r for r in page1 if r.role == "body" and r.size >= body_size * 1.18 and len(r.text.strip()) > 4]
    if big:
        top = max(r.size for r in big)
        cluster = [r for r in big if r.size >= top - 0.6]
        cluster.sort(key=lambda r: r.y0)
        # keep the contiguous block around the first (largest) candidate
        block = [cluster[0]]
        for r in cluster[1:]:
            if r.y0 - block[-1].y1 <= 1.8 * r.height:
                block.append(r)
        title_text = " ".join(r.text.strip() for r in block)
        out["title"] = title_text
        out["title_page"] = block[0].page
        out["title_bbox"] = [round(v, 2) for v in block[0].bbox]
        for r in block:
            r.role = "title"
        bottom = max(r.y1 for r in block)
        abstract_top = None
        for r in page1:
            if r.y0 > bottom and re.match(r"^\s*(abstract|摘要)\b", r.text.strip(), re.IGNORECASE):
                abstract_top = r.y0
                break
        limit_y = abstract_top if abstract_top is not None else bottom + 200
        below = [r for r in page1 if bottom - 1 < r.y0 < limit_y and r.role == "body"]
        authors: list[Row] = []
        person = re.compile(r"\b([A-Z]\.\s*)?[A-Z][a-z]{1,15}(\s+[A-Z][a-z]{1,15})?\b")
        for r in below:
            text = r.text.strip()
            if len(text) > 160:
                continue
            names = person.findall(text)
            name_like = len(names) >= 2
            if "@" in text or (AFFIL_RE.search(text) and not name_like and len(text) < 90):
                out["affiliations"].append(text)
                r.role = "affiliation"
            elif r.size >= body_size * 0.85 and len(authors) < 20:
                authors.append(r)
                r.role = "authors"
        if authors:
            authors.sort(key=lambda r: (round(r.y0 / 4.0), r.x0))
            out["authors"] = "; ".join(r.text.strip() for r in authors)

    for i, r in enumerate(page1):
        if re.match(r"^\s*(abstract|摘要)\s*[:.\u2014-]?\s*", r.text.strip(), re.IGNORECASE):
            abs_y = r.y0
            lead = re.sub(r"^\s*(abstract|摘要)\s*[:.\u2014-]?\s*", "", r.text.strip(), flags=re.IGNORECASE)
            # Collect by geometry, not by reading-order position: the abstract
            # block sits between its heading and the first numbered section, and
            # a column-detection mistake must not truncate it.
            stop_y = None
            for other in page1:
                if other.y0 > abs_y + 10 and re.match(r"^\s*(\d{1,2}|[IVX]{1,4})\.?\s+[A-Z]", other.text.strip()):
                    stop_y = other.y0
                    break
            rows_in_block = []
            for nxt in page1:
                if nxt is r or nxt.y0 <= abs_y + 1:
                    continue
                if stop_y is not None and nxt.y0 >= stop_y - 1:
                    continue
                if nxt.role in ("heading", "caption", "title", "authors", "affiliation"):
                    continue
                rows_in_block.append(nxt)
            if rows_in_block:
                mid = (min(x.x0 for x in rows_in_block) + max(x.x1 for x in rows_in_block)) / 2
                rows_in_block.sort(key=lambda x: (0 if (x.x0 + x.x1) / 2 < mid else 1, x.y0, x.x0))
                # Author/affiliation blocks often extend below the abstract
                # heading; drop leading fragments and marker lines so the text
                # starts at a real sentence.
                while rows_in_block:
                    first = rows_in_block[0].text.strip()
                    junk = (len(first) < 25
                            or re.search(r"[∗†‡]", first)
                            or re.match(r"(?i)^(author contributions|equal contribution|corresponding author|"
                                        r"work performed while|authors? contributed)", first))
                    if not junk and first[:1].isupper():
                        break
                    rows_in_block.pop(0)
            block = ([lead] if lead else []) + [x.text.strip() for x in rows_in_block]
            text = ""
            for piece in [b for b in block if b]:
                if text.endswith("-") and piece[:1].islower():
                    text = text[:-1] + piece
                else:
                    text = (text + " " + piece).strip()
            out["abstract"] = text[:3000]
            out["abstract_page"] = r.page
            out["abstract_bbox"] = [round(v, 2) for v in r.bbox]
            break
    for r in page1[:200]:
        m = KEYWORD_RE.match(r.text.strip())
        if m:
            out["keywords"] = [k.strip() for k in re.split(r"[;,，；]", r.text.strip()[m.end():]) if k.strip()]
            break
    text_head = " ".join(r.text for r in page1[:200])
    m = DOI_RE.search(text_head)
    if m:
        out["doi"] = m.group(1)
    return out


# --------------------------------------------------------------------------- headings
def detect_headings(rows: list[Row], body_size: float, line_height: float) -> list[tuple[Row, int, str, str]]:
    """Return (row, level, number, title) for rows that are section headings.

    Deliberately conservative: a false heading splits a paragraph and pollutes
    the outline, which is worse than a missing minor heading.
    """
    found: list[tuple[Row, int, str, str]] = []
    prev_body: Row | None = None
    for r in rows:
        if r.role in NOT_HEADING_ROLES or r.role in ("header", "footer", "figure_text", "table_text", "rotated"):
            continue
        if r.role == "footnote":
            continue
        text = r.text.strip()
        core = text.strip(" .:：")
        gap_above = None if prev_body is None or prev_body.page != r.page else r.y0 - prev_body.y1
        prev_body = r
        if not text or len(core) > 110:
            continue
        # "78.7 81.9 80.0 83.1" matches the numbering pattern but is table data.
        letters = sum(ch.isalpha() for ch in core)
        if letters < 3 or letters < 0.35 * len(core):
            continue
        if core.count(".") >= 1 and core.replace(".", "").strip().replace(" ", "").isdigit():
            continue
        lower = core.lower()
        words = core.split()
        is_keyword = lower in KEYWORD_HEADS and len(words) <= 4
        m = HEADING_RE.match(core)
        numbered = bool(m) and len(words) <= 14 and not core.endswith((".", "。", "，", ","))
        size_big = r.size >= body_size * 1.1
        bold_short = r.bold and len(words) <= 12
        spaced = gap_above is not None and gap_above >= 0.45 * line_height
        if is_keyword:
            pass
        elif numbered and (size_big or bold_short or spaced):
            pass
        elif size_big and len(words) <= 12 and spaced:
            pass
        elif bold_short and spaced and not core.endswith((".", "。", "!", "?", ";", ":")) and not is_caption_row(r):
            pass
        else:
            continue
        number = ""
        title = core
        level = 1
        if m and lower not in KEYWORD_HEADS:
            number = m.group("num").strip(".")
            level = min(4, number.count(".") + 1)
            title = m.group("rest").strip()
        found.append((r, level, number, title))
        r.role = "heading"
        r.meta["section_title"] = title
    # unnumbered headings get levels from their relative font size
    sizes = sorted({round(r.size, 1) for r, _l, _n, _t in found}, reverse=True)
    out = []
    for r, level, number, title in found:
        if not number and title.lower() not in KEYWORD_HEADS and len(sizes) > 1:
            level = min(4, sizes.index(round(r.size, 1)) + 1)
        out.append((r, level, number, title))
    return out


def build_sections(headings) -> list[Section]:
    sections = []
    for r, level, number, title in headings:
        sections.append(Section(sid=f"s{len(sections) + 1:02d}", level=level, number=number,
                                title=title, page=r.page, bbox=r.bbox))
    return sections


def assign_sections(paras, sections: list[Section], headings) -> None:
    if not sections:
        return
    lookup = {(h.page, round(h.y0, 1)): s for h, s in zip([h[0] for h in headings], sections)}
    cur: Section | None = None
    for p in paras:
        first = p.rows[0]
        hit = lookup.get((first.page, round(first.y0, 1)))
        if hit is not None:
            cur = hit
        if cur is not None:
            p.section_id = cur.sid
            cur.paragraphs.append(p.pid)


# --------------------------------------------------------------------------- back matter
def find_references(rows: list[Row]) -> tuple[list[dict], int, int]:
    """Split the reference list into entries.

    Returns (entries, first_entry_index, stop_index) so the caller can also tag
    those rows and keep them out of the body paragraph stream.
    """
    start = None
    for i, r in enumerate(rows):
        if r.role == "heading" and REF_HEAD_RE.match(r.text.strip()):
            start = i
            break
    if start is None:
        return [], -1, -1
    entries: list[dict] = []
    buf: list[Row] = []
    # Reference markers come in many shapes: [1], [ADG+16], 12., 12)
    num_re = re.compile(r"^\s*(?:\[[A-Za-z0-9+.\-]{1,16}\]|\d{1,3}[.)])\s+")
    sec_rows = []
    stop = len(rows)
    for i in range(start + 1, len(rows)):
        r = rows[i]
        if r.role in ("header", "footer", "figure_text", "table_text", "rotated"):
            continue
        if r.role == "heading":
            stop = i
            break
        sec_rows.append(r)
    if not sec_rows:
        return [], start, start + 1
    # Reference lists are often set in two columns; the hanging indent is per
    # column, so the left margin has to be measured per (page, column).
    margins: dict[tuple[int, int], float] = {}
    for r in sec_rows:
        key = (r.page, r.column)
        margins[key] = min(margins.get(key, r.x0), r.x0)

    def flush():
        if not buf:
            return
        text = " ".join(b.text.strip() for b in buf)
        text = re.sub(r"-\s+", "-", text)
        entries.append({"index": len(entries) + 1, "text": text, "page": buf[0].page,
                        "bbox": [round(v, 2) for v in buf[0].bbox], "rows": len(buf)})
        buf.clear()

    prev = None
    for r in sec_rows:
        numbered = bool(num_re.match(r.text))
        left = margins[(r.page, r.column)]
        hanging = (prev is not None and r.x0 <= left + 1.5 and prev.x0 > left + 1.5
                   and (prev.page, prev.column) == (r.page, r.column))
        new_column = prev is not None and (prev.page, prev.column) != (r.page, r.column)
        if numbered or hanging or new_column or not buf:
            flush()
            buf.append(r)
        else:
            buf.append(r)
        prev = r
    flush()
    return entries, start, stop


def find_equations(rows: list[Row]) -> list[Equation]:
    eqs: list[Equation] = []
    for i, r in enumerate(rows):
        text = r.text.strip()
        if not text:
            continue
        m = EQ_LABEL_RE.search(text)
        mathy = sum(ch in MATH_CHARS for ch in text)
        looks_math = mathy >= 2 or r.mathy
        label_row = None
        if not m and 0 < i + 1 < len(rows):
            nxt = rows[i + 1]
            if re.fullmatch(r"\(\s*\d{1,3}[a-z]?\s*\)", nxt.text.strip()) and abs(nxt.y0 - r.y0) < 2.5 * r.height:
                m = EQ_LABEL_RE.search(nxt.text.strip())
                label_row = nxt
        if m and (looks_math or len(text) > 25):
            eqs.append(Equation(eid=f"eq{len(eqs) + 1:02d}", page=r.page,
                                bbox=(r.x0, r.y0, (label_row or r).x1, max(r.y1, (label_row or r).y1)),
                                label=f"({m.group(1)})", text=text))
            r.meta["equation"] = f"({m.group(1)})"
    return eqs


def find_footnotes(rows: list[Row], body_size: float, page_height: float) -> list[dict]:
    out = []
    for r in rows:
        if r.role != "body":
            continue
        if r.size <= body_size * 0.93 and r.y0 >= 0.62 * page_height and FOOTNOTE_START.match(r.text):
            r.role = "footnote"
            out.append({"page": r.page, "bbox": [round(v, 2) for v in r.bbox],
                        "text": r.text, "size": round(r.size, 2)})
    return out


# --------------------------------------------------------------------------- floats
def attach_figures(image_boxes: list[tuple], rows: list[Row], page: int,
                   page_w: float, page_h: float) -> list[Figure]:
    figs: list[Figure] = []
    captions = [r for r in rows if is_caption_row(r)]
    for box in image_boxes:
        area = (box[2] - box[0]) * (box[3] - box[1])
        if area < 0.004 * page_w * page_h:
            continue
        fig = Figure(fid=f"p{page:02d}-f{len(figs) + 1:02d}", page=page, bbox=box, kind="raster")
        best = None
        for r in captions:
            if caption_label(r)[0] != "figure":
                continue
            dy = r.y0 - box[3]
            if -0.2 * (box[3] - box[1]) <= dy <= 3.5 * r.height and r.x0 < box[2] and r.x1 > box[0]:
                best = r
                break
            dy2 = box[1] - r.y1
            if best is None and -0.2 * (box[3] - box[1]) <= dy2 <= 2.5 * r.height \
                    and r.x0 < box[2] and r.x1 > box[0]:
                best = r
        if best is not None:
            fig.caption = best.text.strip()
            fig.caption_row = best.meta.get("row_id", "")
            best.role = "caption"
        figs.append(fig)
    return figs


def attach_table_captions(tables: list[Table], rows: list[Row]) -> None:
    captions = [r for r in rows if is_caption_row(r) and caption_label(r)[0] == "table"]
    for t in tables:
        for r in captions:
            if r.page != t.page:
                continue
            above = -2.5 * r.height <= (r.y1 - t.bbox[1]) <= 3.0 * r.height
            below = -2.5 * r.height <= (t.bbox[3] - r.y0) <= 3.0 * r.height
            if (above or below) and r.x0 < t.bbox[2] and r.x1 > t.bbox[0]:
                t.caption = r.text.strip()
                t.caption_row = r.meta.get("row_id", "")
                r.role = "caption"
                break


def document_language(rows: list[Row]) -> str:
    cjk = sum(1 for r in rows for ch in r.text if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for r in rows for ch in r.text if ch.isascii() and ch.isalpha())
    if cjk == 0:
        return "en"
    if latin == 0:
        return "zh"
    return "zh-en" if cjk > latin * 0.15 else "en"


def font_histogram(rows: list[Row]) -> list[dict]:
    c: Counter = Counter()
    for r in rows:
        c[round(r.size, 1)] += len(r.text)
    return [{"size": k, "chars": v} for k, v in c.most_common(8)]
