"""Assembly of the case result: output-contract filling, QA, honesty fields."""
from __future__ import annotations

import re
import unicodedata

from .model import Paragraph, Section, Table

SCHEMA = "pdfparse-result-v1"

ALIASES = {
    "title": ("title", "paper_title", "标题", "题目", "论文标题"),
    "authors": ("authors", "author", "作者", "作者与单位"),
    "affiliations": ("affiliation", "affiliations", "单位", "机构", "作者单位"),
    "abstract": ("abstract", "摘要", "summary"),
    "sections": ("sections", "section_titles", "section", "headings", "outline", "structure",
                 "章节", "章节结构", "结构", "目录", "大纲"),
    "paragraphs": ("paragraphs", "paragraph", "body", "body_text", "full_text", "text", "content",
                   "正文", "全文", "段落", "文本"),
    "tables": ("tables", "table", "表格", "表"),
    "figures": ("figures", "figure", "captions", "figure_captions", "图", "图注", "图表", "图片"),
    "equations": ("equations", "equation", "formulas", "formula", "公式", "数学公式"),
    "references": ("references", "reference", "bibliography", "参考文献", "引用"),
    "page_count": ("page_count", "pages", "num_pages", "n_pages", "页数", "总页数"),
    "footnotes": ("footnotes", "footnote", "脚注"),
    "headers_footers": ("headers", "footers", "header_footer", "页眉", "页脚", "页眉页脚"),
    "language": ("language", "lang", "语言"),
    "keywords": ("keywords", "key_words", "关键词"),
    "doi": ("doi",),
    "metadata": ("metadata", "meta", "元数据"),
    "layout": ("layout", "columns", "版式", "分栏"),
    "provenance": ("provenance", "evidence", "locations", "定位", "出处", "来源"),
}
QUESTION_FIELDS = ("question", "questions", "answer", "answers", "qa", "问题", "答案", "问答")


def norm(name: str) -> str:
    name = unicodedata.normalize("NFKC", str(name)).strip().lower()
    return re.sub(r"[\s_\-/·]+", "_", name)


def _match(name: str) -> str | None:
    n = norm(name)
    for canon, keys in ALIASES.items():
        for k in keys:
            if n == k or n.startswith(k + "_") or n.endswith("_" + k) or k in n.split("_"):
                return canon
    for q in QUESTION_FIELDS:
        if q in n:
            return "question"
    return None


def build_value(canon: str, doc: dict, paragraphs: list[Paragraph], sections: list[Section],
                tables: list[Table], retrieval: dict) -> tuple[object, str]:
    if canon == "title":
        return doc["front_matter"].get("title", ""), "first page, largest font row"
    if canon == "authors":
        return doc["front_matter"].get("authors", ""), "first page, below title"
    if canon == "affiliations":
        return doc["front_matter"].get("affiliations", []), "affiliation lines"
    if canon == "abstract":
        return doc["front_matter"].get("abstract", ""), "Abstract heading block"
    if canon == "sections":
        return [{"id": s.sid, "level": s.level, "number": s.number, "title": s.title, "page": s.page}
                for s in sections], "heading rows ordered by page/column"
    if canon == "paragraphs":
        return [{"id": p.pid, "page": p.page_start, "bbox": [round(v, 2) for v in p.bbox],
                 "section_id": p.section_id, "text": p.text} for p in paragraphs], "reading-order paragraphs"
    if canon == "tables":
        return [{"id": t.tid, "page": t.page, "rows": t.n_rows, "cols": t.n_cols,
                 "caption": t.caption, "markdown": t.to_markdown()} for t in tables], "find_tables grid"
    if canon == "figures":
        return [f.as_dict() if hasattr(f, "as_dict") else f for f in doc["figures"]], "image regions + nearest caption row"
    if canon == "equations":
        return [e.as_dict() if hasattr(e, "as_dict") else e for e in doc["equations"]], \
            "math rows and right-aligned equation numbers"
    if canon == "references":
        return doc["references"], "reference section split by entry markers"
    if canon == "page_count":
        return doc["stats"]["pages"], "document page count"
    if canon == "footnotes":
        return doc["footnotes"], "small-font bottom rows"
    if canon == "headers_footers":
        return doc["headers_footers"], "repeated top/bottom rows"
    if canon == "language":
        return doc["language"], "character-class ratio"
    if canon == "keywords":
        return doc["front_matter"].get("keywords", []), "keyword line"
    if canon == "doi":
        return doc["front_matter"].get("doi", ""), "front matter / metadata"
    if canon == "metadata":
        return doc["metadata"], "PDF metadata"
    if canon == "layout":
        return doc["layout"], "gutter detection per band"
    if canon == "provenance":
        return ({"paragraphs": len(paragraphs), "tables": len(tables),
                 "note": "every item carries page + bbox"}, "geometry of each extracted item")
    if canon == "question":
        return retrieval, "BM25 evidence passages; the answer itself is composed by the agent"
    return None, ""


def fill_contract(fields: list[dict], doc: dict, paragraphs, sections, tables, retrieval) -> dict:
    filled = []
    for f in fields:
        canon = _match(f["name"])
        value, how = build_value(canon, doc, paragraphs, sections, tables, retrieval) if canon else (None, "")
        if canon == "question":
            status = "needs_agent_reasoning"
        elif value in (None, "", [], {}):
            status = "not_found"
        else:
            status = "filled"
        filled.append(
            {
                "name": f["name"],
                "type": f.get("type", ""),
                "required": f.get("required", True),
                "status": status,
                "matched_as": canon,
                "filled_by": how,
                "value": value,
            }
        )
    return {
        "fields": filled,
        "filled": sum(1 for f in filled if f["status"] == "filled"),
        "needs_agent_reasoning": [f["name"] for f in filled if f["status"] == "needs_agent_reasoning"],
        "unfilled": [f["name"] for f in filled if f["status"] == "not_found"],
    }


def qa(doc: dict, paragraphs, rows_by_page: dict, stats: dict, line_height: float, pages) -> dict:
    """Consistency checks that are cheap and would catch a broken run."""
    violations = 0
    checked = 0
    for page, rows in rows_by_page.items():
        prev = None
        for r in rows:
            if prev is not None and prev.band == r.band and prev.column == r.column:
                checked += 1
                if r.y0 < prev.y0 - 1.5 * line_height:
                    violations += 1
            prev = r
    leaks = 0
    head_sigs = {h["text"].strip().lower() for h in doc["headers_footers"]
                 if len(h["text"].strip()) >= 4 and any(c.isalpha() for c in h["text"])}
    for p in paragraphs:
        for r in p.rows:
            if r.text.strip().lower() in head_sigs:
                leaks += 1
    text = "\n".join(p.text for p in paragraphs)
    bad = sum(text.count(ch) for ch in ("\ufffd", "\u25a1"))
    cid = len(re.findall(r"\(cid:\d+\)", text))
    empty = [st["page"] for _r, _i, st in pages if st["chars"] < 50]
    return {
        "reading_order_checks": checked,
        "reading_order_violations": violations,
        "header_footer_chars": len(doc["headers_footers"]),
        "header_footer_leaks_in_body": leaks,
        "replacement_chars": bad,
        "cid_glyphs": cid,
        "pages_without_text": empty,
        "paragraphs": len(paragraphs),
        "avg_chars_per_page": round(doc["stats"]["text_chars"] / max(1, doc["stats"]["pages"]), 1),
        "tables_detected": len(doc["tables"]),
        "figures_detected": len(doc["figures"]),
        "equations_detected": len(doc["equations"]),
        "references_detected": len(doc["references"]),
    }


def uncertainty(doc: dict, contract: dict, q: dict, stats: dict) -> list[dict]:
    out = []
    if doc["stats"]["encrypted"]:
        out.append({"kind": "encrypted_pdf", "detail": "document is encrypted; text extraction may be incomplete"})
    for pno in stats.get("image_only_pages", []):
        out.append({"kind": "image_only_page", "page": pno,
                    "detail": "no text layer; OCR is required and was only attempted if tesseract is installed"})
    if q["replacement_chars"] or q["cid_glyphs"]:
        out.append({"kind": "unmapped_glyphs", "detail": f"{q['replacement_chars']} replacement chars, "
                                                          f"{q['cid_glyphs']} (cid:) glyphs — font has no ToUnicode map"})
    if not doc["references"]:
        out.append({"kind": "references_not_found", "detail": "no reference heading or entries were located"})
    if not doc["tables"]:
        out.append({"kind": "no_tables_detected", "detail": "rule-based table finder returned nothing; "
                                                           "tables may be image-only"})
    if not doc["sections"]:
        out.append({"kind": "no_sections", "detail": "no heading rows were recognised; section fields are empty"})
    for name in contract.get("unfilled", []):
        out.append({"kind": "contract_field_unfilled", "field": name,
                    "detail": "no deterministic mapping for this field; left empty rather than guessed"})
    if doc["stats"]["pages"] == 0:
        out.append({"kind": "empty_document", "detail": "PDF has zero pages"})
    return out


def changes(doc: dict, stats: dict) -> list[dict]:
    return [
        {"action": "excluded_figure_internal_text",
         "count": len(stats.get("figure_rows", [])),
         "why": "labels inside figures are not body text and would corrupt reading order"},
        {"action": "removed_running_headers_footers",
         "count": len(doc["headers_footers"]),
         "why": "rows repeated in the top/bottom band across pages, or bare page numbers"},
        {"action": "refused_to_guess",
         "detail": "unreadable regions are reported in qa/uncertainty instead of being completed from context"},
    ]


def render_text(paragraphs: list[Paragraph], tables: list[Table]) -> str:
    lines = []
    page = None
    for p in paragraphs:
        if p.page_start != page:
            page = p.page_start
            lines.append(f"\n<!-- page {page} -->")
        lines.append(f"[{p.pid} p{page} c{p.rows[0].column}] {p.text}")
    for t in tables:
        lines.append(f"\n<!-- table {t.tid} page {t.page} -->")
        lines.append(t.to_markdown())
    return "\n".join(lines)
