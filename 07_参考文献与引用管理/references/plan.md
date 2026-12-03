# Citation run plan v1

Use UTF-8 JSON. Relative paths in the plan are resolved against its directory. Absolute paths also work. Copy supplied source files to the work area only if necessary; citation locations use 1-based text lines and 1-based Unicode code point columns. End columns are exclusive. Quotes must equal the literal text. For PDF/extracted HTML cite the PDF page/section or publisher anchor in `upstream_locator` and retain the exact extracted file and digest rather than referring to work-file rows as original PDF pages.

| Plan field | Value |
|---|---|
| `manuscript` | `.md`, `.markdown` or `.txt` input. Optionally give original path in `manuscript_origin` if working text is derived. |
| `libraries` | `[ {"path":"refs.bib","label":"bib"}, {"path":"refs.ris","label":"export"} ]`. Optional `format` (`bib`, `ris`, `enw`, `csljson`/`json`) overrides file suffix. Qualify ambiguous keys as `library::key`. |
| `bibliography_range` | `[first_line,last_line]`, both inclusive, including old heading; set explicit bounds so later appendix stays in the edit. Omit only if no old list. |
| `style` | `numeric`, `numeric-super`, `author-year`, `footnote`, `csl`; default `numeric`. Optional `bibliography_heading` and `locale` (e.g. `zh-CN`). For `csl`, set `csl` to an actual style file; optional `pandoc` executable path, otherwise `pandoc` on PATH. |
| `registries` | Path or list of paths to publisher/registry JSON snapshot with matched DOI/title/author/year (Crossref object, Crossref `message` record, `lookup_doi.py` results, or normalized records in a list). Optional source records may be wrapped as `{"requested_doi":"...","record":{...},"source_uri":"..."}`. Distinguish verified source from a copied user library; do not pass the same unverified user file as a registry. |
| `merges` | Optional `[{"keep":"formal::key","aliases":["pre::key"],"method":"published_version","rationale":"...","evidence":[...]}]`. For equivalent bilingual labels use `same_work` plus evidence rather than matching translated strings alone. `same_work` does not collapse distinct DOIs. Related versions do not donate fields to the canonical version. |
| `edits` | Exact actions documented below. Organize edits in manuscript order for review (renderer always sorts by original locations). |
| `case_specific_markers` | Optional array of case-defined literal citation markers not recognized by the inventory. Only list actual existing markers, with a reason on each replace/remove edit. |
| `case`, `case_id` | Pass `--case /input/case.json` in Harbor. For a local run `case` can be relative or `case_id` can be a string. |
| `contract_fields` | Map case-specific keys to values traceable to actual output. Use only when needed; see last section. |
| `uncertainty` | Optional array such as `[{"code":"source_unavailable","detail":"no original abstract or full text for Ref. 9","source":{...}}]`. Use for omissions and format/attribution limits, never to conceal them. |

## Anchored edit

```json
{
  "id": "e-01",
  "action": "replace",
  "anchor": {"line": 3, "quote": "[7]"},
  "claim": {"line": 3, "quote": "The drop occurred only at 20 °C."},
  "reason": "The old number pointed to the wrong record in the draft list.",
  "references": [{
    "ref": "bib::test",
    "relation": "supports",
    "rationale": "The result explicitly limits the drop to 20 °C.",
    "evidence": [{"file": "source.txt", "line": 10, "quote": "A drop occurred only at 20 °C.", "upstream_locator":"Results, paragraph 2"}]
  }]
}
```

Valid actions: `replace` old marker with supported source(s); `insert` at a narrow exact anchor with `position` `before`, `after` (default) or `before_punctuation`; `remove` unsupported/wrong citation with reason; `ignore` matched non-citation with reason; `needs_citation` specifies an unsupported claim and reason, with optional inspected evidence. An insertion uses the claim as its anchor unless an even narrower anchor is needed. Use `column` when the literal occurs more than once on that line. For whole sentences split over Markdown physical lines anchor the clause on the line where the citation goes and record the larger context in rationale; avoid artificial upstream coordinates. `prefix` / `suffix` can customize spaces and tabs, e.g. `"prefix":""` inserts `[1]` before Chinese punctuation with no space. Numeric labels do not encode old numbering. `locator` (optional on the reference) is a citation-page label; for generic `footnote` with a page locator use an exact CSL note style. The default `claim` is the anchor; for a legacy marker always supply the actual claim. If citation follows punctuation, the anchor can still sit next to the clause; the script does not infer which nearby sentence is intended.

Evidence accepts `file`, `quote`, `line`, optional `end_line` (inclusive), optional `source_uri`, `upstream_locator`, and `source_name` (display locator for a keyed/digested extract). Use only evidence from the actual linked work. When citing an alias that belonged to a different edition, give the true qualified `evidence_for`; the script refuses outdated quotes. Apply local source/paper permission scope, and remove unrelated notes before sharing case artifacts externally.

## Case output contract

The tool preserves the original contract verbatim in `output_contract` and emits all named fields (plain mapping, list of names/descriptors, or JSON Schema `properties`/`required`). Common aliases map to actual paths, structured fields and status. Compare values and nested shape against the case: a type-compatible guess does not mean the right shape, and an unfilled field is explicit `null`/`partial`. Rerun with `contract_fields` or change final fields from the actual artifacts and run `check`. Keep `case_id`, `status`, `sources`, `uncertainty` and `change_log` honest. If the case wants a differently named final file, create it from the actual output and give that name in the appropriate case fields; keep the canonical audit paths or update all affected references. Do not copy examples, placeholder paths, or describe an ungenerated artifact as complete.

A support quote must be attributable to the selected edition: preserve the actual DOI or exact bibliographic title from the source header in the first 25 lines of the evidence text, or provide `identity` with exact `line`/`end_line` and `quote` in the same text. For a PDF, preserve its actual header plus the page locator in the verified extraction. A metadata-only line cannot substitute for the separate supporting passage. If you cannot trace the excerpt to the cited edition, leave it unresolved. Edit endpoints must be at the actual claim boundary and outside code, links and formulas.
