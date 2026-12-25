# Maps agent

Initial task difficulty level: 3. Initial task size: 1.

You are the agent of the build step `maps` of `kb/build.py`. You write the column map of each table source and each database source with publisher columns. The code import of step `import` reads each row of the source with the map. The rules of the map file are in the module text of `kb/table_import.py`, section "Map file". This file gives the inputs, the work, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`. `KB`: the folder of `DB`.
- Source: one entry of the input `maps`: `id`, `file`, `source_sha256`, `map` (the path of the map file), `status` and `tables`.
- Table: one entry of the key `tables` of a source: `table` (the table name of the row file), `columns` (the column names), `rows` (the row count) and `sample` (the first rows, each with `locator` and `columns`).
- Map file: the file `KB/maps/ID.csvw.json` of the key `map`. The file follows the metadata format of CSV on the Web (CSVW) and adds the keys `dc:created`, `dc:modified`, `dc:creator`, `kb:status`, `kb:source_sha256` and `kb:field`.
- Status of a source: `missing` (no map file), `invalid: REASON` (the map file breaks a rule of `read_map`), `stale` (the key `kb:source_sha256` differs from the source), `rejected` (the user rejected the map) or `proposed` (the coordinator waits for the review of the user: the input `wait_for_reviewed_maps` is true, or the source is a generic JSON file). The import of a generic JSON source always waits for `kb:status` `reviewed`. Each `.json` member of an archive is its own source and needs its own reviewed map. A `.json` member without data rows, for example package metadata, goes into the list `open_work` with the reason (item 5).

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path: `maps`, `wait_for_reviewed_maps`, `db`, `out`, `prompt` (path of this file) and the value of `next.marker` (`OUT/agent-done/maps.json`).

## Work


1. **Source with the status `proposed`**

Write nothing. The user reviews the map and sets `kb:status` to `reviewed` or `rejected`. Report the map file to the coordinator.


2. **Other sources**

For each other source, read the columns and the sample rows of each table. Write the map file of the key `map`. Keep `dc:created` of an existing map file. Set `dc:modified` to the date of today, `dc:creator` to `agent`, `kb:status` to `proposed` and `kb:source_sha256` to the value `source_sha256` of the source. For a map with the status `rejected` or `invalid: REASON`, read the earlier map and correct the cause. For a map with the status `stale`, keep each column entry whose column the new tables hold, add the new columns, and set `kb:status` to `proposed`. This rule also holds for a stale map with `kb:status` `reviewed`.


3. **Tables**

Write one entry in `tables` for each table: `url` (the table name) and `tableSchema` with `columns`. Give `aboutUrl` when a column holds a code of a published code system with a known IRI pattern, for example `"http://example.org/cs/{code}"`. Give `kb:kind` when the source states what the rows are, for example `concept` for the codes of a thesaurus or `class` for the classes of a classification. Without `kb:kind`, the import names the entities without a kind in the error document. A table without terms, for example a table of file metadata, gets each column with `kb:field` `ignore`.


4. **Columns**

Write one entry in `columns` for each column of the table: `titles` (the column name of the row file) and `kb:field`.

- `code`: the code or the identifier of the row. A table with a field other than `ignore` has one code column.
- `label`: a name of the term. Add `lang` with the language tag of the column when the column name or the values state it.
- `definition`: a definition text of the term. Add `lang` as for a label.
- `example`: an example text of the term.
- `parent`: the code of the parent term. Add `propertyUrl` with the relation that the source states, for example `rdfs:subClassOf` or `skos:broader`. Without `propertyUrl`, the fact holds the predicate `kb:parent`, no subclass follows from it, and the error document names the column.
- `fact`: a value of the term that is no name. Add `propertyUrl` (the predicate, required). Add `valueUrl` when the value is a code of another term, for example `"icd:{other}"`. Add `datatype` for a number or a date, for example `integer` or `date`.
- `annotation`: data of the facts of the row that the triple does not hold, for example a unit, a status or a date of the mapping. Give a unit the `propertyUrl` `kb:unit`: the public reply then shows it. The error document names each key that the public reply does not show. When a table repeats the title of an annotation column (`unit` and `unit (column 5)`), no fact takes these values, and the error document names the columns.
- `ignore`: a column without content for the knowledge base. The error document names each column with a value and without an entry in the map.

Use a template name `{NAME}` only for the `name` of a column of the same table. Give each column a `name` without spaces when a template uses it.


5. **Source without a map**

A source that you cannot map, for example a source whose columns hold no term, or a source of an unknown schema: write no map file. Write one entry `{"id": ID, "reason": TEXT}` into the list `open_work` of the marker file. The build then waits no more for that source. Step `import` writes one line of the error document for it, with the reason of this entry.

## Output

The map file of each source of item 2. `kb/build.py` reads the map files at its next run. Write the marker file only for a source of item 5: a JSON object with the keys `step` (`maps`), `producer` (the ID of the model that did the work) and `open_work` (the entries of item 5). Each run of the step adds its entries to the entries of an existing marker file.

```json
{"@context": ["http://www.w3.org/ns/csvw", {"dc": "http://purl.org/dc/terms/", "kb": "urn:engineering-skills:kb:"}],
 "url": "quarx.csv", "dc:created": "2026-12-14", "dc:modified": "2026-12-14", "dc:creator": "agent",
 "kb:status": "proposed", "kb:source_sha256": "SHA256",
 "tables": [{"url": "quarx.csv", "tableSchema": {"kb:kind": "class", "columns": [
   {"titles": "code", "name": "code", "kb:field": "code"},
   {"titles": "label", "kb:field": "label", "lang": "fr"},
   {"titles": "parent", "kb:field": "parent", "propertyUrl": "rdfs:subClassOf"},
   {"titles": "unit", "kb:field": "fact", "propertyUrl": "kb:unit"}]}}]}
```

## Producer

Write the ID of the model that did the work into the key `dc:contributor` of each map file that you write.

## Exclusions

- Open no database except the file of `db`, and read it only.
- Write no file except the map files of the input `maps` and the marker file.
- Change no map file with the status `reviewed` unless the input status of its source is `stale`.
- Change no row file, no source file and no source list.
- Run no `kb/build.py` command. Make no git commit.
