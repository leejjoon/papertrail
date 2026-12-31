# Manuscript interchange format

A generator can give a reviewer a UTF-8 JSON file and access to the matching
Papertrail corpus. Open the file in **Verify citations → Manuscript** or start
the app with `#mode=verify&panel=manuscript`. The browser reads the file locally.

## Example

The [sample manuscript](example-manuscript.json) uses the repository's
`simple` Marker fixture. Download the JSON and
open it against a corpus containing that fixture. The same work is cited twice,
with different claims and different evidence.

```json
{
  "format": "papertrail.manuscript.v1",
  "title": "Typography in sample documents",
  "blocks": [
    ["The sample combines bold and italic type ", {"claim_id": "a"}, "."],
    ["The sample also includes a footnote ", {"claim_id": "b"}, "."]
  ],
  "citations": [
    {
      "claim_id": "a",
      "key": "Sample",
      "doc_id": "simple",
      "verdict": "supported",
      "explanation": "The opening paragraph uses both styles in the same sentence.",
      "evidence": [
        {"node_id": "0002", "quote": "This is bold and italic text", "page": 1}
      ]
    },
    {
      "claim_id": "b",
      "key": "Sample",
      "doc_id": "simple",
      "verdict": "supported",
      "explanation": "The note identifies itself as a footnote.",
      "evidence": [
        {"node_id": "0006", "quote": "This is a footnote."}
      ]
    }
  ]
}
```

## Producer contract

- Use a nonempty `title`. Each entry in `blocks` is a paragraph of text strings
  and inline references. Preserve whitespace around references. Text is rendered
  as text with limited TeX support. HTML in a string remains literal.
- Assign a unique string `claim_id` to **each occurrence of each cited work**.
  A citation of two works has two adjacent references. Supply exactly one
  `citations` row per reference. Block order determines navigation. A repeated
  bibliography `key` can have different evidence each time.
- Supply a nonempty `key`, a `verdict` string and an `explanation` string describing
  how the source bears on this claim. Optional fields include paper `title`,
  manuscript `line` (integer) and `numbers_not_in_paper` (array of strings).
- Use corpus `doc_id` and `node_id` strings. Each item in `evidence` has one
  `node_id` and a verbatim `quote`. Include as many items as needed. Optional
  `section` and one-based `page` help reviewers locate a passage.
- Recheck bindings after draft or bibliography edits. When evidence is unavailable,
  send `"evidence": []`, an appropriate verdict such as `"unchecked"`, and the
  reason in `explanation`. An unresolved paper may have `"doc_id": null`.
  Papertrail looks up each supplied passage and compares the quote with its
  current text after basic formatting and whitespace normalization. An exact
  passage match cannot establish that the paper supports the claim.

## Returning a review

**Save review** preserves the input and adds optional `decision` and `note` fields
to each reviewed row. Values for `decision` are `supports`, `partial`,
`unsupported`, `unsure` and the empty string for an unreviewed citation. Keep the
review together with its draft. An occurrence ID is scoped to that export and
may change or be reused after edits. No decision is written back to a generator
or shared through the Papertrail server.
