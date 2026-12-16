# Public fact annotations in the read-only catalog

The MCP `facts` operation returns an `annotations` object when a stored fact has allowlisted public annotation fields. It exposes these top-level keys:

- `confidence`
- `mapping_date`
- `mapping_justification`
- `printed_scale`
- `printed_values`
- `punctuation_review`
- `source_id`
- `span_language`
- `unit_status`
- `view`

The operation preserves annotation strings exactly, including printed numeric strings and unit or punctuation gaps. Each `punctuation_review` item retains only `location`, `readable_digits` and `unresolved`. The operation omits `author_id` and all unrecognized keys. It omits `annotations` when the stored value is null or contains no allowlisted public field. It keeps fact identifiers, literals, datatype, language and `passage_id` unchanged. The separate `passage_source` operation continues to return passage and edition citations.

The reader parses annotations without updating the KB. When an older KB schema has no `kb_fact.annotations` column, the reader uses the existing fact projection and response shape.
