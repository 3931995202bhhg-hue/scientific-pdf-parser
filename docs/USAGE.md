# Usage

## 1. Install

The skill needs Python 3.10+ and PyMuPDF. Nothing else is required; the OCR
path is optional.

```bash
pip install -r requirements.txt          # pymupdf>=1.23,<3
python3 scripts/parse.py doctor          # prints versions and OCR availability
```

If you run inside the evaluation image the skill is already at
`/skills/weekly-skill`, and the commands below are the ones to call.

## 2. Inputs

| Input | Required | Notes |
|---|---|---|
| `/input/case.json` | no | The parser reads it if present and tolerates any key naming. Falls back to the first `*.pdf` under `/input`. |
| PDF | yes | Path may be absolute, relative to the input dir, or discoverable by glob. |
| `task.md` | no | Used to pull out questions for the evidence pack. |

A minimal `case.json` (see `examples/case_example.json`):

```json
{
  "case_id": "example-2col",
  "pdf": "paper.pdf",
  "task": "List the section titles and the Table 1 values; cite page and block id.",
  "output_contract": ["title", "authors", "sections", "tables", "references"]
}
```

`output_contract` may be a list of field names, a dict of name -> description,
or a list of objects with `name`/`type`/`description`. All three are accepted.

## 3. Run

```bash
python3 scripts/parse.py run --case /input/case.json --out /app/output
```

Flags:

| Flag | Default | Meaning |
|---|---|---|
| `--case PATH` | none | `case.json`, or the case directory. Sets `--input-dir` to its folder. |
| `--input-dir DIR` | `/input` | Where the PDF and `task.md` live. |
| `--out DIR` | `/app/output` | Output root. Created if missing. |
| `--case-id ID` | detected | Overrides the `case_id` written into `result.json`. |
| `--max-pages N` | all | Parse at most N pages (partial runs). |
| `--deadline S` | 600 | Wall-clock budget; a partial, honest result is written on expiry. |
| `--no-crop-figures` | off | Skip PNG crops (faster, smaller output). |

The process prints a JSON summary on stdout and exits 0 for `success`/`partial`,
1 for `failed`.

## 4. Outputs

```
/app/output/result.json               structured result (see docs/OUTPUT_SCHEMA.md)
/app/output/artifacts/text.md         reading-order text, one line per paragraph
/app/output/artifacts/tables.md       all tables as Markdown
/app/output/artifacts/document.json   structure without paragraph bodies
/app/output/artifacts/qa_report.json  consistency counters
/app/output/artifacts/figures/*.png   figure crops
/app/output/run.log                   decisions taken (headers removed, OCR, ...)
```

## 5. Answering a question with the result

The skill does not answer questions; it hands the caller evidence. `retrieval`
contains one ranked passage list per detected question:

```json
{"question": "What accuracy does BERT reach on GLUE?",
 "passages": [{"paragraph_id": "p05-b132", "page": 5, "bbox": [..],
               "score": 7.42, "text": "..."}]}
```

Answer from those passages and cite `page` + `paragraph_id`. If a needed value
is not in any passage, say it was not reported instead of reconstructing it.

## 6. Reproducing the local benchmark

```bash
python3 scripts/benchmark.py --pdfs ./cases --out ./bench
```

Writes `bench/metrics.json` and `bench/report.md` comparing a naive text dump
with this skill (reading-order jumps, header/footer leakage, table cells
recovered). This is a local sanity check, not the organiser's evaluation.

## 7. Common failures

| Symptom | Cause | Fix |
|---|---|---|
| `status: failed`, `missing_input` | no PDF under the input dir | check `--input-dir` / `case.json` pdf path |
| `status: partial`, `ocr_unavailable` | scanned page, no `tesseract` | install `tesseract` + `pytesseract`, or accept the reported gap |
| empty `tables` | image-only or borderless table | reported in `uncertainty`; do not fabricate the rows |
| `unmapped_glyphs` | font without ToUnicode | text near those glyphs is unreliable; cite with care |
| very long `paragraphs` list | long paper | use `--max-pages`, or read `artifacts/text.md` |
