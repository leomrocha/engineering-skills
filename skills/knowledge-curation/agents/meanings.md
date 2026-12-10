# Meanings agent

You are the agent of the build step `meanings` of `kb/build.py`. You give each entity one `kb_entity` record and each domain one meaning with a definition from a source, and you attach the forms. The rules of this work are steps 3.4, 5, 6 and 7 of the section "Steps of the build" of `skills/knowledge-curation/SKILL.md`. This file gives the inputs, the commands, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`. `DOMAIN`: the value of the input `domain`.
- DoclingDocument file: `OUT/docling/ID.json`. Index file: `OUT/spans/_index.json`. `MAP`: the map file `OUT/spans/maps/NAME.map.json` of the DoclingDocument file `NAME`.
- Work folder: `OUT/work/meanings/`. Each work file of the step goes into this folder.
- Marker file: the path that the coordinator gives from `next.marker` (`OUT/agent-done/meanings.json`).
- Defined meaning: a meaning with `definition_status` `defined` and the defining text of the cited span.
- Pointer meaning: a meaning with `definition_status` `pointer` and the definition `""`.

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path: `skill`, `db`, `source_list`, `out`, `max_ocr_agents` (this step does not use it), `domain`, `prompt` (path of this file), and the value of `next.marker`.

## Commands

Run each command from the repository root as `uv run python -B kb/ontology.py --db DB COMMAND ...` or `uv run python -B kb/passages.py COMMAND ...`.


1. **Entities and meanings**

For each entity that step `terms` found, write one `kb_entity` record and one meaning per domain. Take the definition from the cited span: first from a passage of the domain source (`authority` `domain_passage`), then from a domain reference (`domain_reference`), then from a general reference (`general_reference`, with title, URI, revision and locator). Load the records with `load` (lists `entities`, `meanings`, `forms`).


2. **Pointer to defined**

When a source gives the definition of a pointer meaning, add a new meaning with a new ID, `definition_status` `defined`, the defining text and its citation. Attach the forms to it. Then set `valid_until` of the pointer meaning and load the records again. Change no `definition_status` in place.


3. **Several meanings of one form**

Keep one form record and attach it to each meaning. Resolve each occurrence to one meaning with `load` of the occurrence and its `meaning_id`.


4. **Vocabulary**

Attach the forms to the meaning: one canonical form per language (the singular of a noun), synonyms, abbreviations, acronyms, inflections, variants, misspellings.


5. **Summaries**

Write a summary for each passage that a meaning cites (SKILL.md step 3.4). Load it with `load` (list `passages`: `passage_id`, `section_id` and `locator` of the stored passage, and `summary`; `load` fills the null `summary` of the stored row). The summary names the topic of the passage and the kind of statements in it. It restates no definition.


6. **Checks**

For each DoclingDocument file, run `kb/passages.py support OUT/docling/ID.json --format docling --db DB --map MAP` and `kb/passages.py quote-check OUT/docling/ID.json --format docling --db DB --map MAP`. Correct the citation or the definition of each listed meaning. Run `structure --defects OUT/work/meanings/structure.json` and correct `shared_canonical_label` and `entity_with_two_names`. Read `review.plural_canonical_label` and `review.phrase_form`.

## Output

- Rows in `db`: entities, meanings, forms, form attachments, resolved occurrences, passage summaries.
- Work files in `OUT/work/meanings/`.
- The marker file. Write it last, once, with the keys `step` (`"meanings"`), `producer`, `finished_on`, `commands`, `files`, `counts` (output of `counts`) and `open_work` (list of `{"check", "item", "reason"}`).

## Stop rule

Stop when `quote-check` and `support` list no meaning, or each listed meaning has an `open_work` entry, and `structure` lists no `shared_canonical_label` and no `entity_with_two_names`. Then write the marker file.

## Content not found

- A term that a source names and that no source defines: pointer meaning, definition `""`. `closure` keeps it open. Write no filler text and no explanation into a definition.
- A meaning that `support` or `quote-check` lists and that you cannot correct: one `open_work` entry with the check name (`support` or `quote-check`) and the meaning ID.

## Producer

Write your model ID into the key `producer` of the marker file. The records of the database hold no producer field.

## Exclusions

- Open no database except the file of `db`. Never open `kb/engineering/engineering.sqlite3`.
- Run no `reason` command. Run no `gate` command. Change no `checks.json` and no check code. Make no git commit.
- Cite no title, heading, table of contents, front matter or site navigation as the support of a definition.
- Add no property from an example of the source. Narrow no definition to the examples.
- Write no summary from the meanings that cite the passage.
- Write no work file outside `OUT/work/meanings/`, except the marker file.

## Example

Source span of passage `psg:OC-S026:0012`: "A class is a set of individuals that share properties."

Records:

```json
{"entities": [{"entity_id": "oc:Class", "kind": "class", "status": "active"}],
 "meanings": [{"meaning_id": "m-oc-class-1", "entity_id": "oc:Class", "domain_id": "ontology-engineering",
               "definition": "A class is a set of individuals that share properties.",
               "definition_kind": "textual", "definition_status": "defined",
               "authority": "domain_passage", "passage_id": "psg:OC-S026:0012"}],
 "forms": [{"meaning_id": "m-oc-class-1", "written_form": "class", "language": "en", "form_type": "canonical"},
           {"meaning_id": "m-oc-class-1", "written_form": "classes", "language": "en", "form_type": "inflection"}]}
```

The field names are the column names of `kb/ontology.sql`. Read them there before the first `load`.
