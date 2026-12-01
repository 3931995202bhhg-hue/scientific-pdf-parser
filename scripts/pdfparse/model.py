"""Data model for the PDF parsing pipeline.

Every text unit keeps the page number and the bounding box it came from, so
that any later claim can be traced back to a physical location on a page.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable


def bbox_list(bbox: Iterable[float]) -> list[float]:
    return [round(float(v), 2) for v in bbox]


@dataclass
class Span:
    text: str
    bbox: tuple[float, float, float, float]
    size: float
    font: str
    flags: int
    page: int

    @property
    def bold(self) -> bool:
        # PyMuPDF flag bit 4 (16) marks bold; some fonts only say so in the name.
        return bool(self.flags & 16) or any(
            k in self.font.lower() for k in ("bold", "black", "heavy", "semibold")
        )

    @property
    def italic(self) -> bool:
        return bool(self.flags & 2) or any(k in self.font.lower() for k in ("italic", "oblique"))

    @property
    def mathy(self) -> bool:
        f = self.font.lower()
        return any(k in f for k in ("cmmi", "cmsy", "cmex", "symbol", "mt extra", "mtextra",
                                    "euclid", "math", "stix"))


@dataclass
class Row:
    """One visual text row (a line of text after re-grouping spans)."""

    page: int
    bbox: tuple[float, float, float, float]
    text: str
    size: float
    bold: bool = False
    italic: bool = False
    mathy: bool = False
    role: str = "body"          # body|heading|caption|header|footer|footnote|figure_text|reference
    column: int = 0
    band: int = 0
    block: int = -1
    pid: str = ""
    section_id: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def width(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2

    def as_dict(self) -> dict[str, Any]:
        d = {
            "page": self.page,
            "bbox": bbox_list(self.bbox),
            "text": self.text,
            "size": round(self.size, 2),
            "role": self.role,
            "column": self.column,
        }
        if self.pid:
            d["id"] = self.pid
        if self.section_id:
            d["section_id"] = self.section_id
        if self.meta:
            d["meta"] = self.meta
        return d


@dataclass
class Paragraph:
    pid: str
    page_start: int
    page_end: int
    bbox: tuple[float, float, float, float]
    text: str
    rows: list[Row]
    section_id: str = ""
    role: str = "body"
    continued_from: str | None = None

    @property
    def char_len(self) -> int:
        return len(self.text)

    def as_dict(self, include_rows: bool = True) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.pid,
            "pages": [self.page_start, self.page_end] if self.page_end != self.page_start else [self.page_start],
            "page": self.page_start,
            "bbox": bbox_list(self.bbox),
            "section_id": self.section_id,
            "role": self.role,
            "char_len": self.char_len,
            "text": self.text,
        }
        if self.continued_from:
            d["continued_from"] = self.continued_from
        if include_rows:
            d["rows"] = [
                {"page": r.page, "bbox": bbox_list(r.bbox), "text": r.text, "column": r.column}
                for r in self.rows
            ]
        return d


@dataclass
class Table:
    tid: str
    page: int
    bbox: tuple[float, float, float, float]
    n_rows: int
    n_cols: int
    grid: list[list[str]]
    cells: list[dict[str, Any]]
    caption: str = ""
    caption_row: str = ""
    continued_from: str | None = None
    method: str = "pymupdf.find_tables"

    def to_markdown(self) -> str:
        if not self.grid:
            return ""
        width = max(len(r) for r in self.grid)
        rows = [r + [""] * (width - len(r)) for r in self.grid]
        esc = [[(c or "").replace("|", "\\|").replace("\n", " ").strip() for c in r] for r in rows]
        out = ["| " + " | ".join(esc[0]) + " |"]
        out.append("|" + "|".join(["---"] * width) + "|")
        for r in esc[1:]:
            out.append("| " + " | ".join(r) + " |")
        return "\n".join(out)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.tid,
            "page": self.page,
            "bbox": bbox_list(self.bbox),
            "rows": self.n_rows,
            "cols": self.n_cols,
            "caption": self.caption,
            "continued_from": self.continued_from,
            "method": self.method,
            "markdown": self.to_markdown(),
            "cells": self.cells,
        }


@dataclass
class Figure:
    fid: str
    page: int
    bbox: tuple[float, float, float, float]
    caption: str = ""
    caption_row: str = ""
    kind: str = "raster"   # raster|vector|mixed

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.fid,
            "page": self.page,
            "bbox": bbox_list(self.bbox),
            "kind": self.kind,
            "caption": self.caption,
            "caption_row": self.caption_row,
        }


@dataclass
class Equation:
    eid: str
    page: int
    bbox: tuple[float, float, float, float]
    label: str
    text: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.eid,
            "page": self.page,
            "bbox": bbox_list(self.bbox),
            "label": self.label,
            "text": self.text,
        }


@dataclass
class Section:
    sid: str
    level: int
    number: str
    title: str
    page: int
    bbox: tuple[float, float, float, float]
    children: list[str] = field(default_factory=list)
    paragraphs: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.sid,
            "level": self.level,
            "number": self.number,
            "title": self.title,
            "page": self.page,
            "bbox": bbox_list(self.bbox),
            "children": self.children,
            "paragraphs": self.paragraphs,
        }
