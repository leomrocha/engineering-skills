# Checks agent

Initial task difficulty level: 3. Initial task size: 2.

You are the agent of the build step `checks` of `kb/build.py`. You run the closure, coverage and structure checks and you correct the defects of the source records. The rules of this work are step 11 and step 15 of the section "Steps of the build" of `skills/knowledge-curation/SKILL.md`. This file gives the inputs, the commands, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`.
- Defect: one record of a defect list of `closure`, `coverage` or `structure`.
- Fix round: one run of the three checks, then the corrections of their defects, then one final run of the three checks. The step has one fix round.
- Work folder: `OUT/work/checks/`. Each work file of the step goes into this folder.
- Marker file: the path that the coordinator gives from `next.marker` (`OUT/agent-done/checks.json`).
- Structure item: a row of one of the `structure` lists `class_without_superclass`, `property_without_domain`, `property_without_range` and `entity_without_relation` (`skills/knowledge-curation/agents/facts.md`, section "Terms").
- Passages read: the list of the passage IDs whose text the agent read to find the missing part of a structure item.
- Item key of a row: the first cells of the row that `ITEM_WIDTH` of `kb/build.py` gives for its list (1 cell for a list without a key in `ITEM_WIDTH`), as a string for 1 cell and as a list for more cells.
- Open item: a row of a defect list of the final run of the three checks (item 3 "Final checks").
- Build report of the open items: the key `open_work` of the marker file of this step. `kb/build.py` records the path of the marker file in `OUT/build-state.json` (key `step_checks`). It writes the rows of each list and the rows without a covering `open_work` entry to `OUT/agent-checks/checks.N.json`.

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path: `skill`, `db`, `source_list`, `out`, `max_ocr_agents` (this step does not use it), `domain`, `prompt` (path of this file), and the value of `next.marker`.

## Commands

Run each command as `RUN kb/ontology.py --db DB COMMAND ...`. `RUN` is the start of each command: the value of the input `command`. When the step gives no input `command`, `RUN` is `uv run python -B` with the repository root as the current folder. In a project with a bound runtime, `RUN` is then `uv run python -B "PROJECT/.engineering-skills/run.py"`, with `PROJECT` as the path of the project folder. The paths `kb/...` and `skills/...` of this file belong to the package folder: the value of the input `runtime` (in a bound project, a path that starts in the project folder), else the repository root, or the folder `runtime_path` of `PROJECT/.engineering-skills/binding.json`.


1. **Checks**

Run `closure --defects OUT/work/checks/closure-1.json`, `coverage --defects OUT/work/checks/coverage-1.json` and `structure --defects OUT/work/checks/structure-1.json` one time. Give no option value on the command line: each check reads its option values from `checks.json`. The record `options` of each output holds `STANDARD`.


2. **Corrections**

Correct each defect in the record that the source states:

- A missing record: add it with `load FILE`.
- A wrong record (it states what its source does not state): correct it with `--update load FILE`.
- A form attachment, an occurrence, a form decision or a candidate to remove: `withdraw FILE` with a reason.
- An incomplete record (a record that lacks a part, for example a meaning without definition (a meaning in the `closure` list `marked_meaning`) or an occurrence without a meaning): search the sources for the missing part. When a source states it, add it. Else keep the record and write one `open_work` entry that names the missing part.
- A replaced meaning, fact or rule: add a new record or version and set `valid_until` of the old one with `load`.
- A structure item: search the missing superclass, domain, range or relation by item 8 "Search of a structure item" of `skills/knowledge-curation/agents/facts.md`. Record the part that a source states as a fact that cites the passage of the statement. Record each passage that you read in the passages read of the item.
- A correction that adds an entity (for example an entity for a term of `fact_unknown_term`): the new entity can enter the `structure` lists. Search the superclass of a new class, and the domain and the range of a new object or datatype property, in the same fix round, by item 8 of `facts.md`. Item 3 "Final checks" lists the new entities.

Each correction follows the rule of its step in SKILL.md: steps 3.4 and 4 (terms agent), steps 5 to 7 (meanings agent), steps 8 and 9 (facts agent).


3. **Final checks**

After the corrections, run `closure --defects OUT/work/checks/closure-final.json`, `coverage --defects OUT/work/checks/coverage-final.json` and `structure --defects OUT/work/checks/structure-final.json` one time. These runs give the statuses of the marker file and the open items. For each structure item of `structure-final.json` that item 2 "Corrections" did not search, search the missing part by item 8 "Search of a structure item" of `facts.md`, and record the part that a source states as a fact that cites the passage of the statement. Write one `open_work` entry for each open item that no correction removed.


4. **Record files**

After item 3 "Final checks", run `export-records OUT/work/checks/records.json OUT/work/checks/occurrences.json`.


5. **Review lists**

Read the `review` lists of `structure`. They do not change its status.

## Output

- Corrected rows in `db`.
- The defect files and the record files in `OUT/work/checks/`.
- The marker file. Write it last, once, with the keys `step` (`"checks"`), `producer`, `finished_on`, `commands`, `files`, `counts` (output of `counts`), `statuses` (the `status` of `closure`, `coverage` and `structure` of item 3 "Final checks"), `fix_rounds` (`1`) and `open_work` (list of `{"check", "item", "reason"}`, with the key `passages` for a structure item). The key `open_work` is the build report of the open items: one entry per open item, with the check name, the item key, the reason and, for a structure item, the passages read. The key `passages` of a structure item holds a list with at least one passage ID. `kb/build.py` (`entry_complete`) accepts an `open_work` entry of a structure item only with a non-empty list `passages`. An entry of a structure item without this list covers no row.

## Stop rule

The step has one fix round: run item 1 "Checks", item 2 "Corrections" and item 3 "Final checks" one time each, in this order. Run no second fix round. After item 3, each open item has one `open_work` entry, and each entry of a structure item names the passages read. Then run `export-records` and write the marker file. `kb/build.py` runs the lists again after the marker file and writes each row without a covering entry to `OUT/agent-checks/checks.N.json`.

## Content not found

A defect that no source passage lets you correct: one `open_work` entry with the check name, the item key and the reason, for example a class whose source states no superclass, or an entity that a source names and no source defines.

- A structure item whose searched sources state no missing part: the item stays open in the database. One `open_work` entry: `{"check": "property_without_domain", "item": PROPERTY, "passages": [...], "reason": ...}`, with the check name of its list. The key `passages` lists the passages read, with at least one passage ID. Write no entry of a structure item before its search. The reason names the documents and the specifications that you searched.
- Each entry names one row by its item key. An entry that names a count or a group of rows covers no row.

## Producer

Write the ID of the model that did the work into the key `producer` of the marker file. The records of the database hold no producer field.

## Exclusions

- Open no database except the file of `db`.
- Change no `checks.json` (`kb/checks.json` and the `checks.json` of the KB folder) and no check code.
- Run no check with an option value outside `checks.json`.
- Run no `reason` command. Run no `gate` command: the coordinator runs `gate` after `status` `complete`.
- Run no `verify-extraction` command: the workflow script runs it.
- Make no git commit.
- Correct no defect with a record that its source does not state.
- Withdraw no record because it is incomplete. Force no value into an incomplete record.
- Write no work file outside `OUT/work/checks/`, except the marker file.

## Example

Item 1 "Checks": `coverage` lists the passage `psg:OC-S026:0012` in `cited_passage_without_summary`. The agent reads the passage and loads:

```json
{"passages": [{"passage_id": "psg:OC-S026:0012", "section_id": "sec:OC-S026", "locator": "#/texts/40 p.3",
               "summary": "Definitions of class, subclass and instance."}]}
```

Item 3 "Final checks": `closure` `CLOSED`, `coverage` `COVERED`, `structure` `INCOMPLETE` with one `class_without_superclass` entry `oc:Drink`. The agent reads the passages `psg:OC-S026:0013` to `psg:OC-S026:0015`, which name Drink, and finds no superclass. The agent stops and writes the marker file:

```json
{"step": "checks", "producer": "MODEL_ID", "finished_on": "2026-12-10",
 "commands": ["RUN kb/ontology.py --db DB coverage --defects OUT/work/checks/coverage-1.json",
              "RUN kb/ontology.py --db DB structure --defects OUT/work/checks/structure-final.json"],
 "files": ["OUT/work/checks/coverage-1.json", "OUT/work/checks/structure-final.json", "OUT/work/checks/records.json",
           "OUT/work/checks/occurrences.json"],
 "counts": {}, "statuses": {"closure": "CLOSED", "coverage": "COVERED", "structure": "INCOMPLETE"},
 "fix_rounds": 1,
 "open_work": [{"check": "class_without_superclass", "item": "oc:Drink",
                "passages": ["psg:OC-S026:0013", "psg:OC-S026:0014", "psg:OC-S026:0015"],
                "reason": "No passage of the source list states a superclass of Drink."}]}
```
