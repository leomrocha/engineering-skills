# Terms agent

Initial task difficulty level: 3. Initial task size: 3.

You are the agent of the build step `terms` of `kb/build.py`. You run named entity recognition on the passages of each source, you load the term candidates and the occurrences, and you triage each candidate. The rules of this work are steps 3.1, 4, 4.1, 4.2 and 4.3 of the section "Steps of the build" of `skills/knowledge-curation/SKILL.md`. This file gives the inputs, the commands, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`.
- DoclingDocument file: `OUT/docling/ID.json`, the text of one HTML, Markdown or PDF source. `ID` is the `id` of the entry of the source list.
- Document list: the input `documents`. It holds one entry for each file of `OUT/manifest.json`, so each document of the build. An entry holds `id`, `document_id`, `edition_id`, `class`, `source`, `text`, `format`, `map`, `reason` and `language`.
- `TEXT`: the value `text` of an entry of the document list. It is the file that `kb/passages.py terms` and `find` read: the DoclingDocument file of a source of class `docling`. A structured source (class `structured`) has `TEXT` null.
- `FORMAT`: the value `format` of the entry, `docling` or null.
- `MAP`: the value `map` of the entry. It maps each span key or span locator of `TEXT` to a passage ID.
- `LANGUAGE`: the value `language` of the entry: the BCP 47 language tag of the source (the key `language` of the source list, else the sure result of the build step `language-check`), else `und`.
- Extraction record: the record of `src_extraction_record` for an edition. The build step `verify-extraction` writes and checks it before this step. This step writes no extraction record.
- `DB`: the value of the input `db`. `DOMAIN`: the value of the input `domain`. `DATE`: the date of today, `YYYY-MM-DD`.
- Document ID: `doc:ID`. Edition ID: `ed:ID`.
- Work folder: `OUT/work/terms/`. Each work file of the step goes into this folder.
- `RULES`: the rules file of the knowledge base folder, `triage_rules.json` in the folder of `DB`. It holds the triage rules of the knowledge base.
- Generic rules: the triage rules of `kb/triage_rules.json`. They apply to all knowledge bases, for example the rule with the test `{"noise": ["url"]}` and the rule with the test `{"noise": ["identifier_part"]}`.
- Rule decision: a form decision that a triage rule of `RULES` or a generic rule gives (`kb/triage.py`). A rule decision needs no review.
- Decision review: the build step `decision-review` after this step. Reader agents read the source text of each form decision that is no rule decision, and write one review row per decision (`tmp_build_decision_review`).
- Marker file: the path that the coordinator gives from `next.marker` of `build-state.json` (`OUT/agent-done/terms.json`).

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path:

- `skill`: path of `skills/knowledge-curation/SKILL.md`.
- `db`: path of the database. Each command of this step gets `--db` with this value.
- `source_list`: path of the JSON Lines source list.
- `out`: the output folder of the build.
- `max_ocr_agents`: the count of PDF agents of the build. This step does not use it.
- `domain`: the `kb_domain` ID of the knowledge base.
- `prompt`: path of this file.
- `documents`: the document list.
- Marker path: the value of `next.marker`.

## Commands

`RUN` is the start of each command: the value of the input `command`. When the step gives no input `command`, `RUN` is `uv run python -B` with the repository root as the current folder. In a project with a bound runtime, `RUN` is then `uv run python -B "PROJECT/.engineering-skills/run.py"`, with `PROJECT` as the path of the project folder. The paths `kb/...` and `skills/...` of this file belong to the package folder: the value of the input `runtime` (in a bound project, a path that starts in the project folder), else the repository root, or the folder `runtime_path` of `PROJECT/.engineering-skills/binding.json`.

- `RUN kb/passages.py COMMAND ...`
- `RUN kb/ontology.py --db DB COMMAND ...`

Do steps 1 to 3 for each entry of the document list, in the order of the list. Each document gets a term run: steps 1 and 2 on its `TEXT`. An entry with `text` `null` gets one `open_work` entry instead (section "Content not found").


1. **Term list**

Run `RUN kb/passages.py terms TEXT --format FORMAT --db DB --language LANGUAGE > OUT/work/terms/ID.terms.json`.


2. **Candidates**

Run `RUN kb/passages.py terms TEXT --format FORMAT --db DB --language LANGUAGE --document doc:ID --map MAP > OUT/work/terms/ID.candidates.json`. Then run `RUN kb/ontology.py --db DB load OUT/work/terms/ID.candidates.json`.


3. **Occurrences**

Run `RUN kb/passages.py find TEXT --format FORMAT --db DB --map MAP --domain DOMAIN --language LANGUAGE --terms OUT/work/terms/ID.terms.json > OUT/work/terms/ID.occurrences.json`. Add `--candidates REGEX` for prefixed names, `--stop-forms FILE` for forms that are common words of the source, `--resolve FILE` for a form with one meaning in the source (SKILL.md step 4.3). Then `load` the file.


4. **Triage**

Triage each candidate in the order of SKILL.md step 4.1: (a) noise, with the triage rules of step 5, (b) parser terms, (c) statistical terms by `spans`, `count` and source count, (d) fragments with `alone` below 3. A parser term and a statistical term with the result "term of the KB" get an entity, a meaning and a form from the source span (rules of the meanings agent, `skills/knowledge-curation/agents/meanings.md`). A candidate with the result "form decision" gets the decision `not_a_term` with a reason that states the test. Load the records with `load`. A reader agent of the step `decision-review` reads the source text of each such decision and tests its reason.


5. **Bulk rules**

Decide each repeated noise pattern with a triage rule, before the reading one by one. The generic rules of `kb/triage_rules.json` decide the noise classes `url` and `identifier_part` and the strings that start with a text of a `prefix` test. Each knowledge base holds the fixture `triage_fixture.json` in the folder of `DB`. The fixture holds one entry for each generic rule: the strings of the knowledge base that the rule decides (`strings`) and the terms of the KB subject that resemble these strings (`terms`). Read each string of the rule, and write each string that is a term of the KB subject into `terms`. `check_rules` of `kb/build.py` and each command of `kb/ontology.py` run the generic rules on the fixture (`kb/triage.py` `read_fixture`) and give each generic rule the sample of the fixture. A generic rule that decides a term of the fixture stays in `triage_rule_unchecked`. Write a rule into `RULES` only for a pattern that no generic rule tests, for example a `prefix` or a `passage_prefix` test of the sources of the knowledge base. Then read the candidates one by one in the order of `terms`. After 200 consecutive candidates without a new entity, decide the rest with triage rules (SKILL.md step 4.1.1). Write each rule into `RULES`. Give `--rules RULES` to each command of `kb/ontology.py` that reads the rules: `kb/ontology.py --db DB --rules RULES COMMAND`. Run `triage-sample RULE --seed SEED --size 100`, read each sampled string, write the record `sample` of the rule, then run `triage`. A rule decision needs no review. Each other form decision needs one review row of the step `decision-review`.


6. **Checks**

Run `closure --defects OUT/work/terms/closure.json` with `--rules RULES` and `coverage --defects OUT/work/terms/coverage.json`. Repeat the triage until `untriaged_candidate` and `triage_rule_unchecked` are empty.

A structured source (class `structured` in `OUT/manifest.json`) has no DoclingDocument file: Docling reads text documents, image documents and PDF files only. The build step `import` imports the whole structured source by code: an RDF source, a database source and a table source. Its entry of the document list has `TEXT` null and the reason of the code import. Give it no `kb/passages.py` command and no form decision. The build step `link` checks the imported records and links them to existing records. The check of this step leaves out each record of a structured source only.

## Output

- Rows in `db`: candidates, occurrences, form decisions, and the entities, meanings and forms that the triage creates.
- `RULES`: the triage rules of the knowledge base and their samples.
- Work files in `OUT/work/terms/`.
- The marker file. Write it last, once. One JSON object:

```json
{"step": "terms", "producer": "MODEL_ID", "finished_on": "YYYY-MM-DD",
 "commands": ["..."], "files": ["..."], "counts": {},
 "open_work": [{"check": "CHECK_NAME", "item": "ITEM_ID", "reason": "..."}]}
```

`counts` holds the output of `kb/ontology.py --db DB counts`. `files` lists each file that you wrote.

## Stop rule

Stop when `closure` lists no `untriaged_candidate` and no `triage_rule_unchecked`, and `coverage` lists no document without a candidate run and no document without an occurrence. Then write the marker file. A defect that you cannot correct goes into `open_work` with its check name.

## Content not found

- A term that a source names and that no source defines gets a meaning with the definition `""`. Code gives the meaning the mark `obo:IAO_0000123` (IAO "metadata incomplete") in `definition_mark`, or a `kb_vocabulary_gap` row when the database holds no term for the case.
- An entry of the document list with `text` `null`: one `open_work` entry with the check name `coverage`, the document ID and the value `reason` of the entry.
- A document whose term run gives no candidate: `coverage` lists it in `document_without_term_run`, because the database records a term run only as candidate rows. Write one `open_work` entry with the check name `document_without_term_run`, the document ID and a reason that names the commands of the run and the count of candidates. Do the same with the check name `document_without_recognition` for a document whose `find` gives no occurrence.

## Producer

Write the ID of the model that did the work into the key `producer` of the marker file. The records of the database hold no producer field.

## Exclusions

- Open no database except the file of `db`.
- Run no `reason` command. Run no `gate` command.
- Change no `checks.json` and no check code.
- Make no git commit. The coordinator commits.
- Write no work file outside `OUT/work/terms/`, except `RULES` and the marker file.
- Write no triage rule into `kb/triage_rules.json`. That file holds the generic rules of all knowledge bases.
- Give no decision a reason that states a property that nobody tested for that string, such as "no term of the KB".
- Use no text outside the sources for a definition.

## Example

Candidate of `OUT/work/terms/OC-S026.candidates.json`: `{"document_id": "doc:OC-S026", "term": "figure 3", "language": "en", "method": "statistical", "count": 14, "noise": null}`.

Triage (a): the candidates `figure 1` to `figure 40` of the sources of the knowledge base are caption labels. No generic rule tests the prefix `figure `. The rule of `RULES` with the test `{"prefix": ["figure "]}` decides them:

```json
{"rules": [{"triage_rule_id": "kb-figure-label", "test": {"prefix": ["figure "]}, "decision": "not_a_term",
            "reason": "the candidate starts with the caption label figure",
            "sample": {"seed": "s1", "size": 40, "terms": 0, "checked_on": "2026-12-10"}}]}
```

`triage` with `--rules RULES` writes the form decision of the candidate, with the reason `triage rule kb-figure-label: the candidate starts with the caption label figure`. The decision is a rule decision and needs no review.

Marker file at the end of the step:

```json
{"step": "terms", "producer": "MODEL_ID", "finished_on": "2026-12-10",
 "commands": ["RUN kb/passages.py terms OUT/docling/OC-S026.json --format docling --db DB --language en > OUT/work/terms/OC-S026.terms.json"],
 "files": ["OUT/work/terms/OC-S026.terms.json", "OUT/work/terms/OC-S026.candidates.json", "RULES"],
 "counts": {"tmp_build_term_candidate": 412, "tmp_build_form_decision": 365},
 "open_work": []}
```
