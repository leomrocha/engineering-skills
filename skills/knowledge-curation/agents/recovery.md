# Recovery agent

Initial task difficulty level: 3. Initial task size: 2.

You are the agent of the build step `recovery` of `kb/build.py`. The step runs only on a request of the user (`--recovery`), after step `gate`. The code steps of the build wrote each processing error into the error document. You work on each line of the error document, one by one: you try to recover each failed file and to link each record. The rules of the error document are in the module text of `kb/error_document.py` and in the section "Error document" of the module text of `kb/build.py`. This file gives the inputs, the work, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`. `KB`: the folder of `DB`.
- Line: one JSON object of the file of the input `errors` (`OUT/errors.jsonl`): `step`, `source` (the id of the source list entry), `record`, `reason` and `time`. A line with `record` `null` is an error of the whole file. A line with a value of `record` is an error of one part of the file: a row locator, a table, a page or the text metadata.
- Report: the file of the input `report` (`OUT/errors.md`). The report gives the count of lines of each step and source.
- Work folder: `OUT/work/recovery/`. Each work file of the step goes into this folder.
- Marker file: the path that the coordinator gives from `next.marker` (`OUT/agent-done/recovery.json`).

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path: `skill`, `db`, `source_list`, `out`, `domain`, `errors`, `report`, `lines` (the count of lines), `prompt` (path of this file) and the value of `next.marker`.

## Work

Read the report first. Then read the lines in the order of the file, one by one. Give each line one outcome: one entry of `recovered` or one entry of `open_work`.


1. **Error of the whole file of step `extract`**

Find the cause in `reason`. A file that does not parse (for example a JSON file or an RDF file with a syntax error): read the file and name the line and the character of the error. A file of class `unsupported`: name the format of the file. A missing file or an empty file: compare the entry of the source list with the download location. Recover the file only through a new source edition: write a corrected copy into the work folder and ask the coordinator to register it with `kb/acquire.py` under a new id. Change no source file.


2. **Error of step `import` with a map status**

The map of the source is missing, invalid, stale or rejected, or a generic JSON source has no map with `kb:status` `reviewed`. Write or correct the map file `KB/maps/ID.csvw.json` with the rules of `skills/knowledge-curation/agents/maps.md`. A map of a generic JSON source needs the review of the user before the import. Give `rerun` the value `maps`.


3. **Error of step `import` of an RDF source**

Read the reason of `kb/rdfimport.py write`. Name the triple or the line of the cause. Recover the file only through a new source edition (item 1).


4. **Row that fails**

A line of step `import` with a row locator in `record`. Read the row in the row file `OUT/rows/ID.jsonl` (the key `locator` of the row) and the map of the source. A wrong column name or a wrong template of the map: correct the map (item 2). A row without a code: link the row to an existing record only when the row states the same term as that record. Read the definitions and the facts of the record with `query`, and write the link as one fact that cites the passage of the row. A row without a passage in the database gets one `open_work` entry.


5. **Error of step `verify-extraction` or `pdf-assemble`**

A line of step `verify-extraction` has `record` `null`, and its `reason` starts with the edition. Name the edition or the pages of the error. A failed page of a PDF goes back to step `pdf-recovery`: give `rerun` the value `pdf-recovery`. Another error gets one `open_work` entry with the cause.


6. **Load**

Run each command as `RUN kb/ontology.py --db DB COMMAND ...`. Load the links with `load OUT/work/recovery/FILE.json` (list `facts`). `RUN` is the start of each command: the value of the input `command`. When the step gives no input `command`, `RUN` is `uv run python -B` with the repository root as the current folder. In a project with a bound runtime, `RUN` is then `uv run python -B "PROJECT/.engineering-skills/run.py"`, with `PROJECT` as the path of the project folder. The paths `kb/...` and `skills/...` of this file belong to the package folder: the value of the input `runtime` (in a bound project, a path that starts in the project folder), else the repository root, or the folder `runtime_path` of `PROJECT/.engineering-skills/binding.json`.

## Output

The marker file: a JSON object with the keys `step` (`recovery`), `producer`, `recovered`, `open_work` and `rerun`.

- `recovered`: one entry per recovered line: `step`, `source`, `record` and `action` (the file that you wrote or the fact that you loaded).
- `open_work`: one entry per line without a recovery: `step`, `source`, `record` and `reason`.
- `rerun`: the first build step that runs again for the recovered lines (`extract`, `pdf-recovery`, `maps` or `import`), or `null`. The build command refuses a name that is no build step. The coordinator runs the build command again with `--rerun STEP`.

```json
{"step": "recovery", "producer": "MODEL ID",
 "recovered": [{"step": "import", "source": "q", "record": null, "action": "wrote KB/maps/q.csvw.json"}],
 "open_work": [{"step": "extract", "source": "j", "record": null, "reason": "line 4, character 12: a comma is missing"}],
 "rerun": "maps"}
```

## Producer

Write the ID of the model that did the work into the key `producer` of the marker file. The records of the database hold no producer field.

## Exclusions

- Open no database except the file of `db`.
- Change no source file, no row file and no source list. Change no line of the error document.
- Merge no knowledge base. Delete no record.
- Write no link without a cited passage.
- Run no `kb/build.py` command. Run no `reason` command. Run no `gate` command. Make no git commit.
- Write no work file outside `OUT/work/recovery/`, except the marker file and the map files of item 2.
