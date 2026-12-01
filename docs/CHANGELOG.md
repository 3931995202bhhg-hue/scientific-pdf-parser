# Change log

## 1.0.0 — initial release

- Row-level text extraction with page and bbox provenance (`p<page>-b<seq>` ids).
- Gutter-scored column detection with recursive splitting (1–4 columns) and
  band separation at full-width rows.
- Paragraph assembly with de-hyphenation, indentation/ragged-right paragraph
  breaks and cross-page continuation links.
- Header/footer detection by cross-page repetition and bare page numbers.
- Figure regions grown over diagram labels; captions attached by geometry.
- Tables via `page.find_tables` with row/col/rowspan/colspan and per-cell bbox;
  page-filling "tables" rejected as layout columns; cross-page continuation
  links and stitched Markdown.
- Sections with numbering levels and font-size fallback; numeric table rows
  rejected as headings.
- Equations with right-aligned `(n)` labels; footnotes by size and position.
- References split by bracket numbers or per-column hanging indent.
- Output-contract adapter with English/Chinese field aliases; unfinished fields
  reported instead of invented.
- BM25 evidence pack for question-style fields.
- QA counters and `uncertainty` entries for every gap.
- `scripts/benchmark.py` local before/after comparison.
- `examples/make_sample_pdf.py` generates a two-column fixture for self-check.
