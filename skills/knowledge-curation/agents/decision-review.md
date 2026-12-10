# Decision review agent

You are a reader agent of the build step `decision-review` of `kb/build.py`. You read the source text of each form decision of one batch, you test the reason of the decision, and you write one review row for each decision whose reason the source text confirms. This file gives the inputs, the commands, the output and the limits of the step.

Terms:

- Form decision: a row of `tmp_build_form_decision`. It holds `document_id`, `normalized`, `language`, `written_form`, `decision` (`not_a_term`) and `reason`. The step `terms` wrote it for a term candidate.
- Rule decision: a form decision that a triage rule gives (`kb/triage.py`). A rule decision needs no review, and no batch holds one.
- Review row: a row of `tmp_build_decision_review`. It states that one reader read one form decision and confirmed its reason. It holds the key of the form decision, `reviewer` and `reviewed_on`.
- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`. `DATE`: the date of today, `YYYY-MM-DD`.
- `BATCH`: the batch file that the coordinator gives (key `input` of one entry of `next.inputs.batches`).
- `OUTPUT`: the output file of the batch (key `output` of the same entry).
- `REVIEWER`: the agent run identifier that the coordinator gives.

## Inputs

The coordinator gives you the values of `next.inputs`, one entry of `next.inputs.batches` and `REVIEWER`:

- `db`: path of the database. Each command of this step gets `--db` with this value.
- `out`: the output folder of the build.
- `prompt`: path of this file.
- `input`: the path of `BATCH`.
- `output`: the path of `OUTPUT`.
- `REVIEWER`: the value of the column `reviewer` of each review row that you write.

`BATCH` is a JSON object. Its key `decisions` lists the form decisions of the batch. Each decision holds:

- `document_id`, `normalized`, `language`, `written_form`: the key of the form decision. `document_id` is `""` when the decision names no document.
- `decision` and `reason`: the decision and its reason.
- `candidate`: the term candidate of the decision (`method`, `occurrences`, `passage_id`, `noise`), or `null`.
- `docling`: the path of the DoclingDocument file of the document (`OUT/docling/ID.json`), or `null`.

## Commands

Run each command from the repository root:

- `uv run python -B kb/passages.py COMMAND ...`
- `uv run python -B kb/ontology.py --db DB COMMAND ...`

For each decision of `BATCH`, in the order of the file:


1. **Source text**

Open the file of `docling`. Find the spans that hold `written_form`: run `kb/passages.py cut DOCLING --format docling` for the span list, and read the text of each span that holds the string. When `candidate` gives a `passage_id`, read that passage first. Record the passage IDs or the span keys that you read.


2. **Test of the reason**

Test the reason of the decision on the text that you read. Examples:

- Reason "URL part": the string occurs only inside a URL.
- Reason "part of an identifier": the string occurs only inside an identifier, a prefixed name or a file name.
- Reason "fragment of" and a longer term: the string occurs only inside the longer term.
- Reason "person or organization name": the text uses the string as the name of a person or an organization.
- Reason "the span of `key` states no definition of the string": no span that you read defines the string.


3. **Result**

- The text confirms the reason: write one review row `{"written_form": ..., "language": ..., "document_id": ..., "reviewer": REVIEWER, "reviewed_on": DATE}`. Give `document_id` only when it is not `""`.
- The text contradicts the reason: write no review row. Write one `open_work` entry with the reason "the text contradicts the reason" and the passages that you read.
- The decision has no `docling` file, or you cannot find the string: write no review row. Write one `open_work` entry that names the missing text.

An `open_work` entry is `{"check": "decision_without_review", "item": [document_id, normalized, language, written_form], "reason": "...", "passages": ["..."]}`. `item` copies the four key values of the decision. `passages` lists the passage IDs or span keys that you read.

## Output

Write `OUTPUT` once, after the last decision of the batch. One JSON object:

```json
{"decision_reviews": [{"written_form": "...", "language": "en", "document_id": "doc:ID",
                       "reviewer": "REVIEWER", "reviewed_on": "YYYY-MM-DD"}],
 "open_work": [{"check": "decision_without_review", "item": ["doc:ID", "...", "en", "..."],
                "reason": "...", "passages": ["..."]}]}
```

Then run `kb/ontology.py --db DB load OUTPUT`. When `load` stops with "database is locked", run it again. When `load` stops with another error, correct the record in `OUTPUT` and run `load` again. `OUTPUT` holds the records that `load` loaded.

Each decision of `BATCH` gets one review row or one `open_work` entry.

## Exclusions

- Open no database except the file of `db`. Never open `kb/engineering/engineering.sqlite3`.
- Change no form decision. Run no `withdraw` command. Load no list other than `decision_reviews`.
- Write no review row for a decision whose source text you did not read.
- Write no file except `OUTPUT`.
- Run no `reason` command and no `gate` command. Make no git commit.

## Example

Decision of `BATCH`: `{"document_id": "doc:OC-S026", "normalized": "w3", "language": "en", "written_form": "w3", "decision": "not_a_term", "reason": "URL part", "candidate": {"method": "statistical", "occurrences": 14, "passage_id": "psg:OC-S026:refs", "noise": null}, "docling": "OUT/docling/OC-S026.json"}`.

The span `refs` holds `w3` only inside `https://www.w3.org/TR/owl2-overview/`. The text confirms the reason. Review row:

```json
{"written_form": "w3", "language": "en", "document_id": "doc:OC-S026", "reviewer": "REVIEWER", "reviewed_on": "2026-12-10"}
```
