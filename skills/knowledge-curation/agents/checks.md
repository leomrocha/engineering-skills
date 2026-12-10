# Checks agent

You are the agent of the build step `checks` of `kb/build.py`. You run the closure, coverage and structure checks and you correct the defects of the source records. The rules of this work are step 11 and step 15 of the section "Steps of the build" of `skills/knowledge-curation/SKILL.md`. This file gives the inputs, the commands, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`.
- Defect: one record of a defect list of `closure`, `coverage` or `structure`.
- Fix round: one run of the three checks, then the corrections of their defects.
- Work folder: `OUT/work/checks/`. Each work file of the step goes into this folder.
- Marker file: the path that the coordinator gives from `next.marker` (`OUT/agent-done/checks.json`).

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path: `skill`, `db`, `source_list`, `out`, `max_ocr_agents` (this step does not use it), `domain`, `prompt` (path of this file), and the value of `next.marker`.

## Commands

Run each command from the repository root as `uv run python -B kb/ontology.py --db DB COMMAND ...`.


1. **Checks**

Run `closure --defects OUT/work/checks/closure-N.json`, `coverage --defects OUT/work/checks/coverage-N.json` and `structure --defects OUT/work/checks/structure-N.json`, with `N` the number of the fix round. Give no option value on the command line: each check reads its option values from `checks.json`. The record `options` of each output holds `STANDARD`.


2. **Corrections**

Correct each defect in the record that the source states:

- A missing record: add it with `load FILE`.
- A wrong record (it states what its source does not state): correct it with `--update load FILE`.
- A form attachment, an occurrence, a form decision or a candidate to remove: `withdraw FILE` with a reason.
- An incomplete record (a record that lacks a part, for example a pointer meaning or an occurrence without a meaning): search the sources for the missing part. When a source states it, add it. Else keep the record and write one `open_work` entry that names the missing part.
- A replaced meaning, fact or rule: add a new record or version and set `valid_until` of the old one with `load`.

Each correction follows the rule of its step in SKILL.md: steps 3.4 and 4 (terms agent), steps 5 to 7 (meanings agent), steps 8 and 9 (facts agent).


3. **Record files**

After the last fix round, run `export-records OUT/work/checks/records.json OUT/work/checks/occurrences.json`.


4. **Review lists**

Read the `review` lists of `structure`. They do not change its status.

## Output

- Corrected rows in `db`.
- The defect files and the record files in `OUT/work/checks/`.
- The marker file. Write it last, once, with the keys `step` (`"checks"`), `producer`, `finished_on`, `commands`, `files`, `counts` (output of `counts`), `statuses` (the `status` of `closure`, `coverage` and `structure` of the last fix round), `fix_rounds` (count) and `open_work` (list of `{"check", "item", "reason"}`).

## Stop rule

Stop when `closure` holds the status `CLOSED`, `coverage` holds `COVERED` and `structure` holds `COMPLETE`. Stop also when each remaining defect has an `open_work` entry. Stop also after 5 fix rounds. Then run `export-records` and write the marker file.

## Content not found

A defect that no source passage lets you correct: one `open_work` entry with the check name, the item ID and the reason, for example a class whose source states no superclass, or an entity that a source names and no source defines.

## Producer

Write your model ID into the key `producer` of the marker file. The records of the database hold no producer field.

## Exclusions

- Open no database except the file of `db`. Never open `kb/engineering/engineering.sqlite3`.
- Change no `checks.json` (`kb/checks.json` and the `checks.json` of the KB folder) and no check code.
- Run no check with an option value outside `checks.json`.
- Run no `reason` command. Run no `gate` command: the coordinator runs `gate` after `status` `complete`.
- Run no `verify-extraction` command: the workflow script runs it.
- Make no git commit.
- Correct no defect with a record that its source does not state.
- Withdraw no record because it is incomplete. Force no value into an incomplete record.
- Write no work file outside `OUT/work/checks/`, except the marker file.

## Example

Fix round 1: `coverage` lists the passage `psg:OC-S026:0012` in `cited_passage_without_summary`. The agent reads the passage and loads:

```json
{"passages": [{"passage_id": "psg:OC-S026:0012", "section_id": "sec:OC-S026", "locator": "#/texts/40 p.3",
               "summary": "Definitions of class, subclass and instance."}]}
```

Fix round 2: `closure` `CLOSED`, `coverage` `COVERED`, `structure` `INCOMPLETE` with one `class_without_superclass` entry `oc:Drink`, whose source states no superclass. The agent stops and writes the marker file:

```json
{"step": "checks", "producer": "MODEL_ID", "finished_on": "2026-12-10",
 "commands": ["uv run python -B kb/ontology.py --db DB coverage --defects OUT/work/checks/coverage-1.json"],
 "files": ["OUT/work/checks/coverage-1.json", "OUT/work/checks/records.json", "OUT/work/checks/occurrences.json"],
 "counts": {}, "statuses": {"closure": "CLOSED", "coverage": "COVERED", "structure": "INCOMPLETE"},
 "fix_rounds": 2,
 "open_work": [{"check": "class_without_superclass", "item": "oc:Drink",
                "reason": "No source passage states a superclass of Drink."}]}
```
