---
name: scientific-pdf-parser
description: >
  Parse a scientific PDF into a structured, page-anchored result: reading-order
  body text across single/two/multi-column layouts, section hierarchy, tables
  with cell-level provenance, figure and caption locations, equation labels,
  references, running headers/footers and footnotes. Use when a task needs the
  actual content of a paper PDF as structured data (extraction, question
  answering with citations, translation, comparison of reported values), or
  when plain text dumping loses column order, table structure or traceability.
  Outputs result.json plus human-inspectable text/table artifacts, with every
  item carrying a page number and bounding box.
---

# Scientific PDF Parser

Deterministic parser for scientific PDFs. It does one job: turn a PDF into
structured content where **every extracted item can be pointed back to a page
and a rectangle**, and where anything unreadable is reported instead of
invented. No model calls, no network, no guesses.

## When to use it

- A paper PDF must be read as data: sections, paragraphs, tables, figures,
  equations, references.
- A downstream task (Q&A, translation, numeric comparison) needs citations of
  the form "page 4, block p04-b012", not just a wall of text.
- A two-column or multi-column layout is being flattened wrongly by
  `pdftotext`/`page.get_text()`, or table rows are being read as prose.

Do **not** use it to understand a paper's science: it recovers structure and
wording, it does not interpret results. Figure and formula *meaning* is out of
scope; they are located and labelled, not explained.

## Run it

```bash
# 1. check the environment (2 seconds, no PDF needed)
python3 scripts/parse.py doctor

# 2. parse one case
python3 scripts/parse.py run --case /input/case.json --out /app/output

# equivalent, with an explicit input directory
python3 scripts/parse.py run --input-dir /input --out /app/output --deadline 600
```

`case.json` is optional in shape: the parser locates the PDF by value
(any `*.pdf` string, else the first PDF under `--input-dir`), the task text by
key name or `task.md`, and the required output fields by key name
(`output_contract`, `expected_output`, `fields`, ...). Nothing is hard-coded to
a particular case schema.

Useful flags: `--max-pages N` (cap work), `--deadline SECONDS` (stop early and
still write an honest partial result), `--no-crop-figures` (skip PNG crops),
`--case-id ID` (override the detected case id).

## What it writes

```
<out>/result.json              structured result, the only file a grader needs
<out>/artifacts/text.md        reading-order text with [pid page column] prefixes
<out>/artifacts/tables.md      every table as Markdown, keyed by table id
<out>/artifacts/document.json  full structure without the paragraph text
<out>/artifacts/qa_report.json consistency counters
<out>/artifacts/figures/*.png  cropped figure images (when PyMuPDF can render)
<out>/run.log                  decisions taken while parsing
```

`result.json` core shape (see `docs/OUTPUT_SCHEMA.md` for every field):

```json
{
  "schema_version": "pdfparse-result-v1",
  "case_id": "...",
  "status": "success | partial | failed",
  "input":   {"pdf": "...", "sha256": "...", "pages": 16},
  "document": {
    "front_matter": {"title": "...", "authors": "...", "abstract": "..."},
    "sections":   [{"id": "s07", "level": 1, "number": "3", "title": "BERT", "page": 3}],
    "paragraphs": [{"id": "p03-b077", "page": 3, "bbox": [...], "section_id": "s07", "text": "..."}],
    "tables":     [{"id": "p06-t01", "page": 6, "rows": 7, "cols": 10, "markdown": "...", "cells": [...]}],
    "figures":    [{"id": "p03-f01", "page": 3, "bbox": [...], "caption": "Figure 1: ..."}],
    "equations":  [{"id": "eq01", "page": 4, "label": "(1)", "text": "..."}],
    "references": [{"index": 1, "text": "...", "page": 10, "bbox": [...]}],
    "captions": [], "footnotes": [], "headers_footers": [],
    "cross_page_links": [], "table_continuations": []
  },
  "output_contract": {"fields": [{"name": "...", "status": "filled", "value": ...}], "unfilled": []},
  "retrieval": {"questions": [{"question": "...", "passages": [{"paragraph_id": "...", "page": 4, "bbox": [...]}]}]},
  "qa": {...}, "uncertainty": [...], "changes": [...]
}
```

## How it works (short version)

1. **Rows, not blocks.** Spans are regrouped into visual rows with coordinates;
   rows inside figures or table grids are classified as such and kept out of the
   body stream.
2. **Gutters, then bands.** Columns are found by scoring candidate vertical
   cuts (text on both sides, few narrow rows crossing). Full-width rows cut the
   page into bands; each band is read left column then right, top to bottom.
3. **Structure.** Headings need numbering, font growth or a bold short line with
   vertical clearance; references are split by numbering or per-column hanging
   indent; equations are math rows with a right-aligned `(n)`; captions attach to
   the nearest figure/table by geometry.4. **Evidence.** Every paragraph, table cell, figure and equation keeps its page
   and bbox. Text that cannot be decoded (no text layer, missing ToUnicode, `(cid:)`)
   is listed in `uncertainty`, never filled in from context.

## Output contract filling

If the case declares required fields, each is mapped by name (English or
Chinese) to a parsed structure: `title`, `authors`, `abstract`, `sections`,
`paragraphs`, `tables`, `figures`, `equations`, `references`, `page_count`,
`footnotes`, `headers_footers`, `layout`, `provenance`, ... A question/answer
field is *not* answered by the skill (there is no model in it). Instead it
returns `status: "needs_agent_reasoning"` and a BM25 evidence pack: ranked
paragraphs with page and bbox, so the calling agent can answer and cite.

## Failure handling

| Situation | Behaviour |
|---|---|
| No PDF found | `status: "failed"`, `error`, `uncertainty[].kind = missing_input` |
| Encrypted PDF, empty password rejected | `status: "failed"`, `kind = encrypted_pdf` |
| Scanned page, no text layer | page image is reported; OCR is attempted only if `tesseract` exists, otherwise `kind = ocr_unavailable` with the page number |
| Font without Unicode map | `replacement_chars` / `cid_glyphs` counters, `kind = unmapped_glyphs` |
| Timeout / crash | partial `result.json` is already on disk; the failure stage is recorded |
| Missing table/reference structure | empty list plus an explicit `uncertainty` entry |

`status` is `success` only when no uncertainty entries remain; `partial` means
some pages or structures are missing and are listed.

## Self-check before trusting a run

```bash
python3 scripts/parse.py doctor                 # dependencies
python3 scripts/parse.py run --case examples/case_example.json --out /tmp/pdfcheck
python3 scripts/benchmark.py --pdfs examples --out /tmp/pdfbench   # naive vs skill
```

Then read `qa`: `reading_order_violations` should be near zero,
`header_footer_leaks_in_body` should be zero, `pages_without_text` must be
explained by `uncertainty`.

## Limits

- Text-based PDFs only; OCR is a best-effort fallback, not a replacement for a
  proper OCR pipeline.
- Rotated/vertical text is excluded from the body stream (reported, not merged).
- Table detection is rule-based (`page.find_tables`): borderless tables and
  image-only tables can be missed; multi-page tables are linked but not merged
  into one grid.
- Equations are captured as text plus label, not as LaTeX.
- Two-column reference lists are split correctly on the common hanging-indent
  and bracketed styles; unusual bibliography styles may merge entries.
- Not a summariser: no scientific interpretation is produced.
