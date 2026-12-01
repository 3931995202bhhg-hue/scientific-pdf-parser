"""Turn PyMuPDF pages into rows of text with coordinates.

The important work here is:

* regrouping spans into visual rows instead of trusting block boundaries
  (figure labels, tables and two-column text otherwise arrive interleaved);
* separating text that lives *inside* a figure or *inside* a table from body
  text, because it would otherwise be read as paragraphs and as headings;
* dropping rotated margin text (arXiv side stamps) that would otherwise win
  "largest font on page 1" and be reported as the paper title;
* finding the running headers/footers by repetition across pages instead of a
  fixed y threshold.
"""
from __future__ import annotations

import re
import statistics
import unicodedata
from collections import Counter, defaultdict

from .model import Row, Span

LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
    "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st",
}
HEADER_BAND = 0.10
FOOTER_BAND = 0.90
EXCLUDED_ROLES = ("header", "footer", "figure_text", "table_text", "rotated", "title", "authors")


def clean_text(text: str) -> str:
    for lig, rep in LIGATURES.items():
        text = text.replace(lig, rep)
    text = text.replace("\u00ad", "")
    return unicodedata.normalize("NFC", text)


def _join_spans(spans: list[Span]) -> str:
    spans = sorted(spans, key=lambda s: s.bbox[0])
    out = ""
    prev_x1 = None
    prev_size = 0.0
    for sp in spans:
        piece = clean_text(sp.text)
        if not piece:
            continue
        if out and not out.endswith((" ", "-", "\u2013", "\u2014", "/")):
            gap = sp.bbox[0] - (prev_x1 if prev_x1 is not None else sp.bbox[0])
            if gap > 0.22 * max(sp.size, prev_size, 1.0) and not piece.startswith((" ", ".", ",", ")", "]", ";")):
                out += " "
        out += piece
        prev_x1 = sp.bbox[2]
        prev_size = sp.size
    return re.sub(r"[ \t]+", " ", out).strip()


def _overlap_area(a, b) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _center_in(box, region) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0] <= cx <= region[2] and region[1] <= cy <= region[3]


def image_boxes(page) -> list[tuple[float, float, float, float]]:
    boxes = []
    try:
        for info in page.get_image_info():
            if info.get("bbox"):
                boxes.append(tuple(info["bbox"]))
    except Exception:
        pass
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") == 1 and b.get("bbox"):
            boxes.append(tuple(b["bbox"]))
    return cluster_boxes(boxes)


def cluster_boxes(boxes, gap: float = 6.0) -> list[tuple[float, float, float, float]]:
    """Union figure tiles that sit next to each other into one figure region."""
    merged: list[list[float]] = [list(b) for b in sorted(boxes, key=_area, reverse=True)]
    changed = True
    while changed:
        changed = False
        out: list[list[float]] = []
        for box in merged:
            for m in out:
                near_x = box[0] - gap <= m[2] and box[2] + gap >= m[0]
                near_y = box[1] - gap <= m[3] and box[3] + gap >= m[1]
                if near_x and near_y:
                    m[0], m[1] = min(m[0], box[0]), min(m[1], box[1])
                    m[2], m[3] = max(m[2], box[2]), max(m[3], box[3])
                    changed = True
                    break
            else:
                out.append(list(box))
        merged = out
    return [tuple(m) for m in merged]


def absorb_figure_labels(rows: list[Row], regions: list[list[float]]) -> list[list[float]]:
    """Grow each figure region over the short text labels that belong to it.

    Diagram labels ("NSP", "Mask LM", "E1") are ordinary text objects placed
    next to a raster image; without this step they are read as body text and
    wreck both the reading order and the paragraph statistics.
    """
    if not regions:
        return regions
    changed = True
    while changed:
        changed = False
        for r in rows:
            if r.role != "body":
                continue
            text = r.text.strip()
            if len(text) > 60 or text.endswith((".", "。", ":", ";", "?")):
                continue
            for m in regions:
                # 18 pt absorbs labels printed just above/below a diagram
                # (axis names, "NSP", "Start/End Span") without reaching body
                # text, which is protected by the length/punctuation filter.
                if (r.x0 < m[2] + 24 and r.x1 > m[0] - 24 and r.y0 < m[3] + 24 and r.y1 > m[1] - 24):
                    m[0], m[1] = min(m[0], r.x0), min(m[1], r.y0)
                    m[2], m[3] = max(m[2], r.x1), max(m[3], r.y1)
                    r.role = "figure_text"
                    changed = True
                    break
    return regions


def page_rows(page, pno: int, exclude: tuple = ()) -> tuple[list[Row], list, dict]:
    width, height = page.rect.width, page.rect.height
    images = image_boxes(page)
    raw = page.get_text("dict")
    rows: list[Row] = []
    stats = {"page": pno, "width": width, "height": height, "chars": 0,
             "images": len(images), "rotated": 0, "figure_text": 0, "table_text": 0}

    for block in raw["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            direction = line.get("dir", (1, 0))
            rotated = abs(float(direction[1])) > 0.15
            spans = [
                Span(text=s.get("text", ""), bbox=tuple(s["bbox"]), size=float(s.get("size", 0.0)),
                     font=str(s.get("font", "")), flags=int(s.get("flags", 0)), page=pno)
                for s in line.get("spans", []) if s.get("text", "").strip()
            ]
            if not spans:
                continue
            text = _join_spans(spans)
            if not text:
                continue
            bbox = tuple(line["bbox"])
            size = max(s.size for s in spans)
            role = "body"
            if rotated:
                role = "rotated"
                stats["rotated"] += 1
            else:
                inside = sum(_overlap_area(bbox, ib) for ib in images)
                if _area(bbox) > 0 and inside > 0.5 * _area(bbox):
                    role = "figure_text"
                    stats["figure_text"] += 1
                elif any(_center_in(bbox, t) for t in exclude):
                    role = "table_text"
                    stats["table_text"] += 1
            if role == "body":
                stats["chars"] += len(text)
            if re.fullmatch(r"[.·…\-\s]{1,8}", text):
                role = "figure_text"  # leader dots / ellipsis between columns
            rows.append(Row(page=pno, bbox=bbox, text=text, size=size,
                            bold=all(s.bold for s in spans), italic=all(s.italic for s in spans),
                            mathy=sum(s.mathy for s in spans) > len(spans) / 2,
                            role=role, block=block.get("number", -1)))

    rows.sort(key=lambda r: (round(r.cy, 1), r.x0))
    merged: list[Row] = []
    for r in rows:
        if merged:
            p = merged[-1]
            same_row = abs(p.cy - r.cy) <= max(1.6, 0.35 * r.size)
            gap = r.x0 - p.x1
            if same_row and 0 <= gap <= 1.2 * max(r.size, p.size) and p.role == r.role:
                p.text = (p.text + (" " if gap > 0.15 * r.size else "") + r.text).strip()
                p.bbox = (p.bbox[0], min(p.bbox[1], r.bbox[1]),
                          max(p.bbox[2], r.bbox[2]), max(p.bbox[3], r.bbox[3]))
                p.bold = p.bold and r.bold
                continue
        merged.append(r)

    regions = [list(b) for b in images]
    area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in images)
    stats["image_area_frac"] = area / max(1.0, width * height)
    regions = absorb_figure_labels(merged, regions)
    stats["figure_text"] = sum(1 for r in merged if r.role == "figure_text")
    return merged, [tuple(b) for b in regions], stats


def body_font_size(pages) -> float:
    counter: Counter[float] = Counter()
    for rows, _images, _st in pages:
        for r in rows:
            if r.role != "body":
                continue
            counter[round(r.size * 2) / 2] += len(r.text)
    return float(counter.most_common(1)[0][0]) if counter else 10.0


def _sig(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", text.lower())).strip()


def mark_running_heads(pages) -> list[dict]:
    n_pages = len(pages)
    in_band: dict[str, set[int]] = defaultdict(set)
    for rows, _img, st in pages:
        h = st["height"]
        for r in rows:
            if r.role not in ("body",):
                continue
            if r.cy <= HEADER_BAND * h or r.cy >= FOOTER_BAND * h:
                in_band[_sig(r.text)].add(r.page)
    threshold = max(2, int(round(0.25 * n_pages)))
    repeating = {s for s, pageset in in_band.items() if len(pageset) >= threshold}

    log: list[dict] = []
    for rows, _img, st in pages:
        h = st["height"]
        for r in rows:
            if r.role != "body":
                continue
            band = "header" if r.cy <= HEADER_BAND * h else ("footer" if r.cy >= FOOTER_BAND * h else None)
            if band is None:
                continue
            bare = bool(re.fullmatch(r"[-–—\s]*(\d{1,4}|[ivxlcdm]{1,7})[-–—\s]*", r.text.lower()))
            if bare or _sig(r.text) in repeating:
                r.role = band
                log.append({"page": r.page, "band": band, "text": r.text,
                            "why": "bare_number" if bare else "repeated"})
    return log


def estimate_line_height(rows: list[Row]) -> float:
    hs = [r.height for r in rows if r.role == "body" and r.text.strip()]
    return statistics.median(hs) if hs else 12.0
