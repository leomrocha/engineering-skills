# Check an engineering report

The local operator runs `uv run --offline --no-sync python -B scripts/eng_sk.py report` in the package checkout. The command reads one JSON object from standard input. The [launcher](harness.md) selects the report role and drafting skills before rendering. The operator supplies source records and the request. The command reads no database, starts no model and grants no action authority.

## Pipeline example

This synthetic example counts files once per stage. The input supplies two matches for file A and one for B. The denominator contains three distinct files.

```json
{
  "request_id": "progress",
  "original_request": "Show file registration progress.",
  "sections": [
    {
      "kind": "pipeline",
      "data": {
        "steps": [
          {
            "operation": "Register files",
            "location": "sources.jsonl",
            "unit": "files",
            "done": ["A", "A", "B"],
            "population": ["A", "B", "C"],
            "denominator": "files on disk"
          }
        ]
      }
    }
  ]
}
```

The report shows `2 / 3` and `66.7%`. Use a separate stage for proposed statements and imported facts. Supply `null` for an unknown population. The renderer prints a dash for an unknown ratio and for a percentage with a zero denominator.

## Section records

Each section supplies a `kind` and a `data` object. The [fixture suite](../tests/test_reporting.py) gives input examples and the [renderer](../harness/reporting.py) defines each check.

| Kind | Input and operation |
|---|---|
| `dictionary` | Map each term to one definition in `terms`. Place this section before dependent tables. |
| `inventory` | Supply file types by path, register IDs, media target paths, URL references, SQLite row counts and byte counts. The renderer distinguishes references from unique files and prints missing paths separately. |
| `cache` | Identify the project, input database, cache path, actor, trigger and lifetime. Keep filesystem creation and refresh evidence separate. List keyword and range observations individually. |
| `bibliography` | Retain the author, year, title, edition, document language, passage language, path, pages and pending operation. Supply the original passage and source for each translation. |
| `answer` | Pair one question with one answer and locator. |
| `capabilities` | Reconcile the requested inventory with the names, owners, inputs, operations, outputs, reuse types and evidence of the supplied items. |
| `comparison` | Identify both routes and match their input, operation, format, stage, property, unit and conditions. Give each observed value and source, then state the consequence. |
| `action` | Compare recorded effects with operator intent and permissions. When applicable, check trace order, revision preservation, private destination, delegation or acquisition scope. |
| `claim` | Link a conclusion to its evidence class and locator. Supply source excerpts for quotations. Attach applicable drawing observations, lookup history, helper receipt or checker findings. |
| `completion` | Give each task a list of required checks. Supply result codes by check name and the task names that define the requested endpoint. Only `PASS` satisfies a dependency. |

## Result and scope

The command returns `markdown`, individual sections, input gaps and the complete local draft review. `RENDERED` records output generation. `REVIEW` identifies an open endpoint. `BLOCKED` reports a failed section with exit status 1 and preserves independent sections. Invalid requests return exit status 2. A reviewer checks the returned wording signals, actor, domain, assumptions, original sources, translation meaning and engineering consequences. The operator must establish the provenance and completeness of the input records. A receipt hash checks byte consistency only.
