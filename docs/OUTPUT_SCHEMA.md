# Output schema (`pdfparse-result-v1`)

Top level:

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | string | `pdfparse-result-v1` |
| `case_id` | string | Case identifier, from `case.json` when present |
| `status` | `success`/`partial`/`failed` | `success` only when `uncertainty` is empty |
| `input` | object | `pdf`, `bytes`, `sha256`, `pages`, `pdf_found_by`, `case_json`, `task_md` |
| `task` | object | `text` (first 6000 chars), `source` |
| `contract` | object | `source`, `fields` as declared by the case |
| `document` | object | Parsed content, see below |
| `output_contract` | object | Filled contract fields, see below |
| `retrieval` | object | Question -> ranked evidence passages |
| `qa` | object | Consistency counters |
| `uncertainty` | array | Every reason the result may be incomplete |
| `changes` | array | Processing decisions with counts |
| `artifacts` | object | Relative paths of extra files |
| `runtime`, `duration_s` | object/number | Reproducibility metadata |
| `error` | string | Present only when `status` is `failed` |

## `document`

| Field | Contents |
|---|---|
| `language` | `en`, `zh` or `zh-en`, from character-class ratio |
| `stats` | `pages`, `total_pages`, `text_chars`, `image_only_pages`, `metadata`, `encrypted` |
| `front_matter` | `title`, `title_page`, `title_bbox`, `authors`, `affiliations`, `abstract`, `abstract_page`, `abstract_bbox`, `keywords`, `doi` |
| `sections[]` | `id`, `level`, `number`, `title`, `page`, `bbox`, `children`, `paragraphs` |
| `paragraphs[]` | `id`, `page`, `pages`, `bbox`, `section_id`, `role`, `char_len`, `text`, `rows[]` (`page`, `bbox`, `text`, `column`), optional `continued_from` |
| `tables[]` | `id`, `page`, `bbox`, `rows`, `cols`, `caption`, `continued_from`, `method`, `markdown`, `cells[]` (`row`, `rowspan`, `col`, `colspan`, `bbox`, `text`) |
| `figures[]` | `id`, `page`, `bbox`, `kind`, `caption`, optional `image` (relative PNG path) |
| `equations[]` | `id`, `page`, `label`, `bbox`, `text` |
| `references[]` | `index`, `text`, `page`, `bbox`, `rows` |
| `captions[]` | `page`, `bbox`, `kind` (`figure`/`table`), `number`, `text` |
| `footnotes[]` | `page`, `bbox`, `text`, `size` |
| `headers_footers[]` | `page`, `band`, `text`, `why` (`repeated`/`bare_number`) |
| `cross_page_links[]` | `from`, `to`, `page`, `evidence` (both bboxes) |
| `table_continuations[]` | `table`, `continued_from`, `page` |
| `layout` | `body_font_size`, `line_height`, `pages_parsed` |

Ids: paragraphs `p<page>-b<seq>`, tables `p<page>-t<seq>`, figures
`p<page>-f<seq>`, equations `eq<seq>`, sections `s<seq>`.

## `output_contract.fields[]`

| Field | Meaning |
|---|---|
| `name` | Field name exactly as the case declared it |
| `status` | `filled`, `not_found`, `needs_agent_reasoning` |
| `matched_as` | Canonical name the matcher resolved to (e.g. `sections`) |
| `filled_by` | Short description of the mechanism |
| `value` | The value, or `null` |

`unfilled` lists required names with no deterministic mapping — they are left
empty rather than guessed.

## `retrieval`

```json
{"method": "bm25-paragraph", "top_k": 6,
 "questions": [{"question": "...",
                "passages": [{"paragraph_id": "p04-b032", "page": 4,
                              "bbox": [72.0, 210.4, 290.3, 224.7],
                              "score": 6.913, "text": "..."}]}]}
```

Passages are whole paragraphs (capped at 1200 chars). `score` is BM25; it is a
ranking signal, not a confidence.

## `qa`

| Field | Meaning |
|---|---|
| `reading_order_checks` / `reading_order_violations` | adjacent same-column rows that move *up* the page |
| `header_footer_chars` / `header_footer_leaks_in_body` | running heads found / still present in body paragraphs |
| `replacement_chars`, `cid_glyphs` | undecodable glyph counters |
| `pages_without_text` | pages with < 50 extracted chars |
| `avg_chars_per_page`, `paragraphs` | volume checks |
| `tables_detected`, `figures_detected`, `equations_detected`, `references_detected` | structure counts |
| `figure_internal_rows`, `table_internal_rows` | rows deliberately kept out of the body stream |
| `ocr_failures` | per page reason OCR did not run |

## `uncertainty[]`

`kind` is one of `missing_input`, `encrypted_pdf`, `image_only_page`,
`ocr_unavailable`, `unmapped_glyphs`, `references_not_found`,
`no_tables_detected`, `no_sections`, `contract_field_unfilled`, `empty_document`,
`crash`. Entries carry a `page` or `field` when one applies.
