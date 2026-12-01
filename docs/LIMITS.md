# Limits

Everything below is a known boundary. Items are reported in
`result.json.uncertainty` at run time when they apply; they are never silently
patched over.

## Coverage boundaries

1. **Text-layer PDFs only.** If a page has no text layer, the page is counted in
   `qa.pages_without_text` and reported as `image_only_page`. OCR is attempted
   only when `tesseract` and `pytesseract` are installed; when they are not the
   page is reported as `ocr_unavailable` instead of being guessed.
2. **Rotated text is excluded from the body stream.** arXiv side stamps and
   vertical margin text are classified `rotated`; keeping them would corrupt
   both reading order and the "largest font" title heuristic.
3. **Figures are located, not understood.** A figure is a region plus its
   caption. Diagram labels are kept out of the body stream on purpose; they are
   not returned as content.
4. **Formulas are text, not LaTeX.** Sub/superscripts arrive as separate spans
   whose geometry is preserved but whose markup is not reconstructed.
5. **Tables come from rule-based detection** (`page.find_tables`). Borderless
   tables, image-only tables and tables inside a figure are frequently missed.
   Multi-page tables are *linked* (`continued_from`), not merged into one grid;
   stitched Markdown is produced for the common "same header repeated" case only.
6. **Reference styles.** Bracketed/numbered lists and hanging-indent author-year
   lists are handled. Styles where every entry is a single unindented line with
   no numbers (rare) are split only by line breaks and may merge.
7. **No scientific interpretation.** The parser does not summarise, translate,
   compare results, or answer questions; it exposes structure and evidence.

## Layout boundaries

- Nested columns deeper than 4 levels are not split further.
- A page whose gutter is crossed by more than 10% of narrow rows is treated as
  single-column; this protects dense one-column pages but can miss a gutter
  hidden by a full-width watermark.
- Rows that are both inside a table box and part of the body (rare overlapping
  layouts) are treated as table text.

## Operational boundaries

- Memory: a page is processed at a time; very large single pages (> 50 MB of
  content streams) may be slow.
- Time: ~0.6 s/page on a modern laptop for text extraction plus table finding;
  `--deadline` stops cleanly and writes a partial result.
- Determinism: identical input gives identical `result.json` except for
  `runtime.started` and `duration_s`.

## What the skill deliberately does not do

- It does not call a language model, so it cannot answer a question directly or
  repair broken text using context. Those are the caller's job, using
  `retrieval.passages` and the page/bbox anchors.
- It does not modify the PDF or produce a "clean" rebuilt PDF.
- It does not claim completeness: `status` is `partial` whenever any of the
  above applies.
