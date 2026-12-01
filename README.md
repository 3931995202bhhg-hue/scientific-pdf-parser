# scientific-pdf-parser

A skill for turning a scientific PDF into structured, page-anchored data. It is
the submission for the Playground challenge **阅读01｜文献文档解析**
(`product-arena-08-3027d350`).

## What it does

Reads a paper PDF and returns `result.json` containing

- front matter (title, authors, affiliations, abstract, keywords, DOI),
- sections with numbering and hierarchy,
- paragraphs in human reading order, each with page, bbox and a stable id,
- tables as Markdown **plus** every cell with its row/col/span and bbox,
- figures with location and caption, equations with their numbers,
- references, footnotes, running headers/footers,
- an `uncertainty` list and QA counters for anything it could not read.

Two-column layouts are the point: the parser finds the gutter, reads column by
column, and keeps full-width rows as band separators. On a 16-page two-column
paper this cuts "x jumps between consecutive lines" from 1221 to 28 compared to
a naive text dump.

## Quick start

```bash
pip install -r requirements.txt
python3 scripts/parse.py doctor
python3 examples/make_sample_pdf.py examples/paper.pdf
python3 scripts/parse.py run --case examples/case_example.json --out /tmp/pdfcheck
```

The run prints a JSON summary; the result is `/tmp/pdfcheck/result.json` and
`/tmp/pdfcheck/artifacts/text.md`.

## Layout

```
SKILL.md                  the skill definition an agent loads (name/description + runbook)
scripts/parse.py          CLI: `doctor`, `run`
scripts/pdfparse/         implementation
  extract.py              spans -> rows, figure/table/rotated classification, running heads
  layout.py               gutter scoring, bands, paragraph assembly
  structure.py            front matter, headings, references, equations, captions, footnotes
  tables.py               table grid, spans, cross-page stitching
  contract.py             case.json adapter (PDF, task, output contract, case id)
  report.py               contract filling, QA counters, uncertainty, text rendering
  retrieval.py            BM25 evidence pack for question-style fields
scripts/benchmark.py      local naive-vs-skill comparison
docs/                     USAGE, METHOD, LIMITS, OUTPUT_SCHEMA, CHANGELOG
examples/                 example case + a generator for a two-column fixture
```

## Evidence that it runs

`results/` holds outputs from local validation runs: three public papers (16-page
two-column, 15-page single-column, 75-page report) and a synthetic two-page
fixture. `results/summary.json` and `results/benchmark.md` carry the numbers.

These are local measurements on public documents, **not** the organiser's
evaluation and not answers to the fixed cases.

## GitHub

No public repository was created for this submission (no credentials were
available in the authoring environment), so `GITHUB_URL.txt` says so instead of
pointing at an unreachable URL. The full skill tree is in this bundle.
