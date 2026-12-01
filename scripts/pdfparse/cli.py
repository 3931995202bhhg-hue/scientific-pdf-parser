"""Command line entry point.

Run one case end to end and leave result.json plus human-inspectable artifacts
under --out. A partial result is written as soon as page extraction finishes,
so a timeout or crash still leaves something honest behind.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

from . import contract as C
from . import extract as E
from . import layout as L
from . import report as R
from . import retrieval
from . import structure as S
from . import tables as T


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2,
                      default=lambda o: o.as_dict() if hasattr(o, "as_dict") else str(o))
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def doctor() -> int:
    print("pdfparse doctor")
    try:
        import pymupdf
        print(f"  pymupdf      {getattr(pymupdf, '__version__', 'ok')}")
    except Exception as exc:  # noqa: BLE001
        print(f"  pymupdf      MISSING ({exc})")
    try:
        import pypdf
        print(f"  pypdf        {pypdf.__version__} (optional fallback, not used)")
    except Exception:
        print("  pypdf        optional, not installed")
    tess = shutil.which("tesseract")
    print(f"  tesseract    {tess or 'not installed (image-only pages are reported, never guessed)'}")
    print(f"  python       {sys.version.split()[0]}")
    return 0


def _ocr_page(page) -> tuple[str, str]:
    if not shutil.which("tesseract"):
        return "", "tesseract_not_installed"
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except Exception:
        return "", "pytesseract_not_installed"
    try:
        pix = page.get_pixmap(dpi=250)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        lang = os.environ.get("PDFPARSE_OCR_LANG", "eng")
        return pytesseract.image_to_string(img, lang=lang).strip(), "tesseract"
    except Exception as exc:  # noqa: BLE001
        return "", f"ocr_failed:{type(exc).__name__}"


def _crop(page, bbox, out_path: Path, dpi: int = 160) -> bool:
    try:
        import pymupdf
        pix = page.get_pixmap(dpi=dpi, clip=pymupdf.Rect(bbox))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(out_path))
        return True
    except Exception:
        return False


def parse_case(input_dir: Path, out: Path, case_id: str | None = None,
               max_pages: int = 0, deadline_s: float = 600.0, crop: bool = True,
               case_path: Path | None = None) -> dict:
    t0 = time.monotonic()
    deadline = t0 + deadline_s
    work = out / "artifacts"
    work.mkdir(parents=True, exist_ok=True)

    case, case_src = C.load_case(input_dir, case_path)
    pdf_path, pdf_how = C.find_pdf(case, input_dir)
    task_text, task_src = C.find_task_text(case, input_dir)
    fields, contract_src = C.find_contract(case)
    cid = case_id or C.find_case_id(case, pdf_path, input_dir)

    result: dict = {
        "schema_version": R.SCHEMA,
        "case_id": cid,
        "status": "failed",
        "input": {"pdf": str(pdf_path) if pdf_path else None, "pdf_found_by": pdf_how,
                  "case_json": case_src, "task_md": task_src,
                  "case_keys": sorted(case.keys()) if isinstance(case, dict) else []},
        "task": {"text": task_text[:6000], "source": task_src},
        "contract": {"source": contract_src, "fields": fields},
        "runtime": {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "host": sys.platform,
                    "python": sys.version.split()[0]},
    }
    if not pdf_path:
        result["error"] = "no PDF found in case.json or input directory"
        result["uncertainty"] = [{"kind": "missing_input", "detail": "no PDF under the input directory"}]
        _write_json(out / "result.json", result)
        return result

    result["input"].update({"bytes": pdf_path.stat().st_size, "sha256": _sha256(pdf_path)})

    try:
        import pymupdf
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"pymupdf unavailable: {exc}"
        _write_json(out / "result.json", result)
        return result

    log: list[str] = []
    try:
        doc = pymupdf.open(str(pdf_path))
        if doc.needs_pass and not doc.authenticate(""):
            result["error"] = "encrypted PDF, empty password rejected"
            result["uncertainty"] = [{"kind": "encrypted_pdf", "detail": "password required"}]
            _write_json(out / "result.json", result)
            return result
        metadata = {k: v for k, v in (doc.metadata or {}).items() if v}
        n_pages = doc.page_count
        limit = min(n_pages, max_pages) if max_pages else n_pages

        # ---- pass 1: tables + image regions (they define exclusion zones)
        table_boxes: dict[int, list] = {}
        tables: list = []
        figures: list = []
        page_heights: dict[int, float] = {}
        for pno in range(1, limit + 1):
            if time.monotonic() > deadline:
                log.append(f"deadline hit before page {pno}")
                break
            page = doc[pno - 1]
            page_heights[pno] = page.rect.height
            try:
                page_tables = T.extract_tables(page, pno, [], page.rect.height)
            except Exception as exc:  # noqa: BLE001
                log.append(f"page {pno}: table finder failed ({type(exc).__name__})")
                page_tables = []
            tables.extend(page_tables)
            table_boxes[pno] = [t.bbox for t in page_tables]
        parsed_pages = len(page_heights)

        # ---- pass 2: rows, with table interiors excluded from body flow
        pages = []
        ocr_notes: list[dict] = []
        for pno in range(1, parsed_pages + 1):
            page = doc[pno - 1]
            rows, images, st = E.page_rows(page, pno, tuple(table_boxes.get(pno, [])))
            if st["chars"] < 30 and st["image_area_frac"] > 0.3:
                text, engine = _ocr_page(page)
                if text:
                    from .model import Row
                    rows.append(Row(page=pno, bbox=tuple(page.rect), text=text, size=10.0,
                                    role="body", meta={"ocr": engine}))
                    st["ocr"] = engine
                    log.append(f"page {pno}: OCR via {engine}, {len(text)} chars")
                else:
                    st["ocr"] = engine
                    ocr_notes.append({"page": pno, "reason": engine})
            pages.append((rows, images, st))

        body_size = E.body_font_size(pages)
        line_h = E.estimate_line_height([r for rows, _i, _s in pages for r in rows]) or 12.0
        hf = E.mark_running_heads(pages)

        ordered_by_page: dict[int, list] = {}
        all_rows: list = []
        for rows, _images, st in pages:
            ordered = L.order_rows(rows, st["width"], line_h)
            ordered_by_page[st["page"]] = ordered
            all_rows.extend(ordered)

        front = S.detect_front_matter(all_rows, body_size)
        headings = S.detect_headings(all_rows, body_size, line_h)
        sections = S.build_sections(headings)
        references, ref_start, ref_stop = S.find_references(all_rows)
        if ref_start >= 0:
            for r in all_rows[ref_start + 1:ref_stop]:
                if r.role == "body":
                    r.role = "reference"
        paragraphs = L.build_paragraphs(all_rows, body_size, line_h)
        S.assign_sections(paragraphs, sections, headings)
        cross = L.link_cross_page(paragraphs)

        partial = dict(result)
        partial.update({"status": "partial", "stage": "pages_extracted",
                        "document": {"paragraphs": len(paragraphs), "sections": len(sections)}})
        _write_json(out / "result.json", partial)

        # ---- figures (need live page for cropping)
        for pno in range(1, parsed_pages + 1):
            page = doc[pno - 1]
            figs = S.attach_figures(pages[pno - 1][1], ordered_by_page.get(pno, []), pno,
                                    page.rect.width, page.rect.height)
            if crop:
                for f in figs:
                    rel = Path("artifacts") / "figures" / f"{f.fid}.png"
                    if _crop(page, f.bbox, out / rel):
                        f.__dict__["image"] = str(rel)
            figures.extend(figs)
        doc.close()

        stitch = T.stitch_continuations(tables, page_heights)
        S.attach_table_captions(tables, all_rows)
        equations = S.find_equations(all_rows)
        footnotes: list = []
        for pno in range(1, parsed_pages + 1):
            footnotes.extend(S.find_footnotes(ordered_by_page.get(pno, []), body_size, page_heights[pno]))
        captions = [{"page": r.page, "bbox": [round(v, 2) for v in r.bbox], "text": r.text,
                     "kind": S.caption_label(r)[0], "number": S.caption_label(r)[1]}
                    for r in all_rows if S.is_caption_row(r)]
        fig_rows = [r for rows, _i, _s in pages for r in rows if r.role == "figure_text"]
        table_rows_count = sum(1 for rows, _i, _s in pages for r in rows if r.role == "table_text")

        doc_dict = {
            "language": S.document_language(all_rows),
            "front_matter": front,
            "sections": sections,
            "tables": tables,
            "figures": figures,
            "equations": equations,
            "references": references,
            "footnotes": footnotes,
            "captions": captions,
            "headers_footers": hf,
            "_pages": pages,
            "metadata": metadata,
            "stats": {
                "pages": parsed_pages,
                "total_pages": n_pages,
                "encrypted": False,
                "metadata": metadata,
                "text_chars": sum(st["chars"] for _r, _i, st in pages),
                "image_only_pages": [st["page"] for _r, _i, st in pages if st["chars"] < 30 and st["image_area_frac"] > 0.3],
            },
            "layout": {"body_font_size": body_size, "line_height": round(line_h, 2),
                       "pages_parsed": parsed_pages},
        }

        questions = C.questions_from_text(task_text)
        retrieval_pack = retrieval.retrieve(paragraphs, questions) if questions else {
            "method": "bm25-paragraph", "questions": [],
            "note": "no question mark found in task text; pass explicit questions to retrieve()"}
        contract_fill = R.fill_contract(fields, doc_dict, paragraphs, sections, tables, retrieval_pack)
        quality = R.qa(doc_dict, paragraphs, ordered_by_page, doc_dict["stats"], line_h, pages)
        quality.update({"pages_parsed": parsed_pages, "total_pages": n_pages,
                        "figure_internal_rows": len(fig_rows), "table_internal_rows": table_rows_count,
                        "ocr_failures": ocr_notes})
        uncertainty = R.uncertainty(doc_dict, contract_fill, quality, doc_dict["stats"])
        for n in ocr_notes:
            uncertainty.append({"kind": "ocr_unavailable", "page": n["page"], "detail": n["reason"]})

        result.update({
            "status": "partial" if (ocr_notes or uncertainty) else "success",
            "document": {
                "language": doc_dict["language"],
                "stats": doc_dict["stats"],
                "front_matter": front,
                "sections": [s.as_dict() for s in sections],
                "paragraphs": [p.as_dict() for p in paragraphs],
                "tables": [dict(t.as_dict(), image=None) for t in tables],
                "figures": [f.as_dict() for f in figures],
                "equations": [e.as_dict() for e in equations],
                "references": references,
                "footnotes": footnotes,
                "captions": captions,
                "headers_footers": hf,
                "cross_page_links": cross,
                "table_continuations": stitch,
                "layout": doc_dict["layout"],
                "metadata": metadata,
            },
            "output_contract": contract_fill,
            "retrieval": retrieval_pack,
            "qa": quality,
            "uncertainty": uncertainty,
            "changes": R.changes(doc_dict, {"figure_rows": fig_rows}),
            "artifacts": {"text": "artifacts/text.md", "tables": "artifacts/tables.md",
                          "qa": "artifacts/qa_report.json", "document": "artifacts/document.json",
                          "figures": "artifacts/figures/"},
            "duration_s": round(time.monotonic() - t0, 2),
        })
        result["input"]["pages"] = n_pages

        _write_json(out / "artifacts" / "document.json",
                    {k: v for k, v in result["document"].items() if k != "paragraphs"})
        (out / "artifacts" / "text.md").write_text(R.render_text(paragraphs, tables), encoding="utf-8")
        (out / "artifacts" / "tables.md").write_text(
            "\n\n".join(f"## {t.tid} (page {t.page})\n\n{t.to_markdown()}" for t in tables), encoding="utf-8")
        _write_json(out / "artifacts" / "qa_report.json", quality)
        _write_json(out / "result.json", result)
        (out / "run.log").write_text("\n".join(log + [f"status={result['status']}",
                                                      f"duration={result['duration_s']}s"]), encoding="utf-8")
        return result
    except Exception as exc:  # noqa: BLE001
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc()[-4000:]
        result["uncertainty"] = [{"kind": "crash", "detail": str(exc)}]
        _write_json(out / "result.json", result)
        return result


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "doctor":
        return doctor()
    if argv and argv[0] == "run":
        argv = argv[1:]
    ap = argparse.ArgumentParser(prog="parse.py")
    ap.add_argument("--case", default=None, help="case.json path (its folder becomes --input-dir)")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--case-id", default=None)
    ap.add_argument("--max-pages", type=int, default=0)
    ap.add_argument("--deadline", type=float, default=600.0)
    ap.add_argument("--no-crop-figures", action="store_true")
    args = ap.parse_args(argv)

    input_dir = Path(args.input_dir)
    case_path = None
    if args.case:
        case_p = Path(args.case)
        if case_p.is_dir():
            input_dir = case_p
            case_path = case_p / "case.json"
        else:
            input_dir = case_p.parent
            case_path = case_p
    out = Path(args.out)
    result = parse_case(input_dir, out, args.case_id, args.max_pages, args.deadline,
                        not args.no_crop_figures, case_path)
    summary = {
        "status": result.get("status"),
        "case_id": result.get("case_id"),
        "result": str(out / "result.json"),
        "pages": result.get("input", {}).get("pages"),
        "sections": len(result.get("document", {}).get("sections", [])),
        "paragraphs": len(result.get("document", {}).get("paragraphs", [])),
        "tables": len(result.get("document", {}).get("tables", [])),
        "figures": len(result.get("document", {}).get("figures", [])),
        "equations": len(result.get("document", {}).get("equations", [])),
        "references": len(result.get("document", {}).get("references", [])),
        "contract_filled": result.get("output_contract", {}).get("filled"),
        "uncertainty": len(result.get("uncertainty", [])),
        "error": result.get("error"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if result.get("status") in ("success", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
