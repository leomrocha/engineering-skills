# Public engineering fact annotations

[Engineering Skills](../README.md) › [Memory and knowledge](../DOCUMENTATION.md#memory-and-knowledge)

The read-only catalog projects typed engineering annotations from `kb_fact.annotations`. Version 1 common fields appear by default on every KB alias. The catalog retains each fact literal, fact ID, passage ID, datatype, language and relationship edge. A rejected or private annotation key does not alter those fact fields.

## Version 1 fields

| Field | Shape | Use |
| --- | --- | --- |
| `quantities` | List of named quantity objects | Source values, units, statuses, ranges, ratios, tolerances, uncertainty, evidence roles and locators |
| `ratio`, `numbers`, `unit` | Existing pair/list/string forms | Legacy quantity fields; ratio accepts `[numerator, denominator]` or a closed object with `numerator`, `denominator` and optional `dimension` and `status` |
| `dimensions` | List of named quantity objects | Dimensions with source values and units |
| `coordinates` | List of `{axis, value, unit?, reference_frame?, datum?, status?}` | Coordinates with an explicit axis and optional named frame or datum |
| `reference_frame`, `orientation`, `datum` | Text or closed typed objects | Coordinate reference and orientation evidence |
| `source` | Locator object or list of source locator objects | Source ID, edition, page, figure, table, passage, locator and evidence role |
| `source__locator` | Closed locator object | Document identity, physical or printed page, optional secondary printed page, figure, table, passage, bounding box and coordinate origin |
| `edition`, `page`, `figure`, `table`, `passage`, `evidence_role` | Text, integer page/figure/table, or typed figure object | Source and figure location |
| `figure_role`, `source_scope`, `axis`, `axis_scope`, `source__language` | Text | Figure role, source scope, axis labels or scope and source language |
| `media` | List of `{reference_id, region?, timestamp?, description?, kind?, locator?}` | Source-linked media regions or time positions |
| `operating_conditions` | List of named value objects | Conditions such as temperature, pressure and load, with units and status |
| `confidence`, `verification_status`, `unresolved` | Finite number, status string, list of strings | Evidence confidence, review state and unresolved content |
| `applicability`, `exceptions`, `validity_period` | Closed objects or string lists | Applicability constraints, exceptions and validity dates |
| `mapping_date`, `mapping_justification`, `source_id`, `printed_values`, `unit_status`, `printed_scale`, `view`, `span_language`, `punctuation_review` | Existing approved shapes | Compatibility with existing annotation consumers |

The catalog adds `schema_version: 1` when it returns any version 1 group. An annotation without `schema_version` uses version 1 for compatibility. An explicit unsupported `schema_version` suppresses new common fields and leaves the original legacy allowlist available. The catalog validates each top-level field independently and keeps valid sibling fields when another field fails validation. It validates each entry of `quantities`, `dimensions` and `coordinates` alone: an entry without a valid form takes no other entry out of the reply. `annotations_withheld` then holds one sentence for each such field, with the count and the positions of the absent entries, for example `quantities[1]`; the first position is 0. Closed nested objects reject undeclared keys. In particular, a locator bounding box accepts only `l`, `t`, `r`, `b` and `coord_origin`.

Figure annotations can retain an integer `figure` number alongside separate `figure_role`, `source_scope`, `axis`, and `axis_scope` fields. The optional `figure` object stores a type, caption, axis list, scale, legend and reference-line labels. Domain-specific analysis notes such as `dimension_value_status`, `reference_line_role`, `specimen_relation`, `mating_face_datums`, `opposing_geometry_and_clearances`, and `assembly_motion` stay private unless the exact alias configures them as extensions. The locator retains document and page identity, bounding box, coordinate origin and passage locator. Curators store each source value beside its evidence role and do not assign unlabeled values to axes, datums or members.

## Alias extensions

An operator can add explicit extensions to an entry in the optional catalog JSON file. The legacy `"alias": "path.sqlite3"` form remains valid. An extension requires an exact alias, one supported scalar/list type and an explicit visibility boolean:

```json
{
  "project-frame": {
    "path": "frames.sqlite3",
    "annotation_extensions": {
      "project_code": {"type": "string", "visible": true},
      "review_count": {"type": "number", "visible": false},
      "assembly_motion": {"type": "string", "visible": true}
    }
  }
}
```

Supported extension types are `string`, `number`, `boolean` and `string_list`. Extensions cannot replace a common or legacy field. The reader omits an extension when no explicit alias definition sets `visible: true`. A visible extension applies only to its exact alias. The search sidecar indexes common fields only; it never stores alias extensions.

## Curation validation

Curators use the same schema function as the MCP and HTTP projections:

```python
from annotation_schema import validate_annotation_fields

invalid = validate_annotation_fields(annotation_object)
```

The function returns the names of malformed declared common or legacy fields, and the position of each malformed entry of `quantities`, `dimensions` and `coordinates`, for example `quantities[1]`. Curators correct or leave unresolved source evidence before importing. It does not reject or remove private producer fields. Unknown keys remain in the canonical annotation JSON and stay out of public responses.

The public `facts` response omits `annotations` when the source has no valid public key. An older knowledge base without the `kb_fact.annotations` column keeps the earlier response shape. MCP and HTTP readers use read-only SQLite connections.

## Structured annotation search

`search_kbs` accepts an optional `annotation_filters` object on the paginated path. The filter keys are `quantity_name`, `unit`, `minimum`, `maximum`, `status`, `verification_status`, `figure_role`, `figure_type`, `axis`, `source_scope`, `evidence_role` and `unresolved`. A numeric bound requires an explicit unit. `minimum` and `maximum` constrain one stored quantity row, so a value from one quantity cannot combine with another quantity's unit or status. Unit symbols compare case-sensitively (`mW` and `MW` remain distinct). Quantity status filters the selected quantity; top-level `verification_status` filters the fact review state independently.

The legacy `numbers` list enters the numeric index only when the annotation also supplies `unit`; those values keep an empty quantity name. The index never assigns them a name. The filter can search them by unit and range without `quantity_name`. Version 1 `quantities` and `dimensions` use their stored quantity name, value, unit and status.

SQLite stores quantity values and common categorical facets in the disposable FTS5 sidecar. Sidecar schema version 6 adds indexed quantity and facet tables. It stores only the fixed public annotation projection; alias extensions and unknown producer keys remain out. If a sidecar is missing, stale or unavailable, structured filters return an explicit incomplete source status and no fallback matches. Run the existing index builder after the source writer commits.

The HTTP and MCP request shape is:

```json
{"term":"","page_size":25,"offset":0,"annotation_filters":{"quantity_name":"width","unit":"mm","minimum":25,"maximum":40,"status":"measured"}}
```

The catalog hydrates matching fact records with citations and the public annotation projection. A request that also selects discovery, media or private records reports those paths as unsupported for structured fact filters. Use an empty `term` for filter-only searches. Nonempty lexical terms continue to constrain results alongside the annotations.
