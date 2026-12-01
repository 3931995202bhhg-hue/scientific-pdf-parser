# Method

This document explains *why* the parser is built the way it is, so the choices
can be checked rather than trusted.

## 1. The four requirements

The task that motivated the skill names four properties. Each maps to a concrete
mechanism here.

| Requirement | Mechanism | Where it is measured |
|---|---|---|
| 提得全 (nothing missing) | every text line is kept as a `Row`; headers/footers and figure labels are *classified*, not deleted, and the counters are reported | `qa.avg_chars_per_page`, `document.headers_footers`, `artifacts/text.md` |
| 排得对 (right reading order) | gutter scoring + band splitting + recursive column split | `qa.reading_order_violations`, `bench/report.md` |
| 拆得清 (clean structure) | heading rules, table grid with spans, equations with labels | `document.sections`, `document.tables[].cells`, `document.equations` |
| 核得回 (traceable) | page + bbox on every item; block ids `p07-b012` | `document.paragraphs[].bbox`, `cells[].bbox`, `figures[].bbox` |

## 2. Rows before blocks

PyMuPDF's block order is a layout guess: in two-column pages it can return
`[left line 1, right line 1, left line 2, ...]`, and inside figures it splits
labels into their own blocks. The parser therefore rebuilds *visual rows* from
spans: spans sharing a baseline are joined, gaps larger than a quarter em become
word breaks, ligatures are normalised, and soft hyphens removed.

Rows that overlap an image region by more than half their area are marked
`figure_text`; rows whose centre falls inside a detected table box are marked
`table_text`. Both are excluded from the body stream but stay in the model, so
nothing is silently dropped.

## 3. Finding columns: scored gutters, not blank strips

A naive "whitespace column" search fails because centred titles and wide
captions cross the gutter. Instead, candidate vertical cuts are scored:

```
score(cut) = min(#rows fully left, #rows fully right) - 4 * #narrow rows crossing
```

with the constraints that each side holds at least 6% of the rows and at most
10% of narrow rows cross. The best cut defines the gutter. Rows crossing it are
*band separators*: the page is cut horizontally at each of them, and every band
is read left column first, then right. Recursion finds a third and fourth column
(e.g. three author blocks or a sidebar).

Why this helps: in a 16-page two-column paper the number of "x-centre jumps"
between consecutive lines drops from 1221 (naive order) to 28.

## 4. Paragraphs

Rows are merged into a paragraph when they share a column, the vertical gap is
under ~0.85 line heights, the size matches, and the next row is indented to the
same left edge or the previous line is ragged (i.e. ends the paragraph). A
sentence that ends with `.`/`:`/`;` followed by a full-width gap also breaks the
paragraph. Hyphenated line breaks are re-joined only when the continuation
starts lowercase (`trans-` + `former`), otherwise the hyphen is kept.

Cross-page continuations are *linked*, not merged: the reader keeps both
fragments with their own coordinates and gets a `cross_page_links` entry, so a
quote can still be pinned to one page.

## 5. Headings and sections

A row becomes a heading if it is short and either

1. matches a numbering pattern (`3`, `3.2`, `A.1`, `IV.`) and has vertical
   clearance from the previous row, or
2. is set larger than the body size (>= 1.1x) with clearance, or
3. is bold, short, unpunctuated, with clearance.

Numeric-only rows are rejected so table cells such as `78.7 81.9 80.0 83.1`
cannot become sections. Levels come from the numbering depth, with font-size
ranking as the fallback for unnumbered headings. Every section keeps the page
and bbox of its heading row.

## 6. Tables

`page.find_tables()` supplies the grid. For each cell the parser records
`row`, `col`, `rowspan`, `colspan` and the page-space bbox; merged cells are
recovered by grouping grid positions that share one bounding box. Tables that
fill most of a page are rejected as layout columns (typically a reference list
that the finder mistakes for a table). Tables continuing at the top of the next
page are linked through `continued_from`, and a stitched Markdown is emitted
without repeating the header row.

## 7. Equations, captions, references, footnotes

- **Equations**: a row counts as math if it carries ≥2 math glyphs or a math
  font, and a trailing `(n)` (same row or the next right-aligned row) becomes
  the label. The equation text is kept verbatim; no LaTeX conversion is
  attempted.
- **Captions**: rows starting `Figure|Fig.|Table|图|表` + number are captions.
  They attach to the nearest figure region or table box by geometry, within a
  few line heights and with horizontal overlap.
- **References**: the section after a `References`/`参考文献` heading is split by
  bracketed/numbered markers; for author-year lists the per-column hanging
  indent is used (the left margin is measured per page *and* per column, which
  is required for two-column bibliographies).
- **Footnotes**: rows set below 93% of body size in the lower part of the page
  that start with a marker (`1`, `*`, `†`) are reported separately.

## 8. Honesty rules

- Unknown output-contract fields are written as `null` with `status:
  "not_found"`; the parser never invents a value to fill a schema.
- Unreadable pages/characters are listed in `uncertainty` with a page number.
- Question fields are marked `needs_agent_reasoning` and receive evidence
  passages; the skill does not fabricate prose answers.
- `status` is `partial` whenever any limitation applies.

## 9. Determinism

No model calls, no network, no randomness. Two runs on the same PDF produce the
same `result.json` (timestamps and durations aside), which is what makes the
numbers in a report checkable.
