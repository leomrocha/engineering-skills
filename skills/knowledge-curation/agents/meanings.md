# Meanings agent

Initial task difficulty level: 3. Initial task size: 2.

You are the agent of the build step `meanings` of `kb/build.py`. You give each entity one `kb_entity` record and each domain one meaning with a definition from a source, and you attach the forms. The rules of this work are steps 3.4, 5, 6 and 7 of the section "Steps of the build" of `skills/knowledge-curation/SKILL.md`. This file gives the inputs, the commands, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`. `DOMAIN`: the value of the input `domain`.
- DoclingDocument file: `OUT/docling/ID.json`. Index file: `OUT/spans/maps/_index.json`. `MAP`: the map file `OUT/spans/maps/ID.json` of the source `ID`.
- Work folder: `OUT/work/meanings/`. Each work file of the step goes into this folder.
- Marker file: the path that the coordinator gives from `next.marker` (`OUT/agent-done/meanings.json`).
- Defined meaning: a meaning with the defining text of the cited span in `definition`.
- Meaning without definition: a meaning with the definition `""`. Code gives it a mark: `kb_meaning.definition_mark` holds the term of the case, by default `obo:IAO_0000123` (IAO "metadata incomplete"). When the database holds no term for the case, code writes a `kb_vocabulary_gap` row in place of the mark. Write no mark and no `definition_mark` into a record.
- Ambiguous occurrence: a row of the `closure` list `ambiguous_occurrence`: `occurrence_id`, `passage_id`, `form_id` and the count of meanings of the form. The form of the occurrence has several current meanings, and the occurrence has no `meaning_id`.
- Missing definition: a row of the `closure` list `marked_meaning` (`meaning_id`, `entity_id`, `definition_mark`) or of the list `entity_without_definition` (`entity_id`).
- Reference work: a published work that defines terms, outside the documents of the source list. Examples: Wikipedia, DBpedia, Wikidata, a dictionary, a published standard, the specification of a vocabulary.
- Citation of a reference work: the columns `reference_title` (title of the page or of the work), `reference_uri` (URL of the page), `reference_edition` (revision ID of the page, for example the Wikipedia `oldid`, or the date of the page version, `YYYY-MM-DD`) and `reference_locator` (section, anchor or paragraph of the defining text).
- License record: one record of the work file `OUT/work/meanings/references.json` for each page of a reference work that a meaning cites: `reference_uri`, `reference_edition`, `license` (the license name that the page states, for example `CC BY-SA 4.0`) and `license_uri` (the URL of the license text). For a page that states no license, `license` and `license_uri` hold `null`.
- Item key of a row: the first cell of the row; for `shared_canonical_label` the first 3 cells, as a list. `kb/build.py` compares the key `item` of each `open_work` entry with the item key of each row (`ITEM_WIDTH`).

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path: `skill`, `db`, `source_list`, `out`, `max_ocr_agents` (this step does not use it), `domain`, `prompt` (path of this file), and the value of `next.marker`.

Web research: AGENTS.md, section "Research and evidence", rule 1, requires the authorization of the owner for web research. Search the web only when the coordinator states that the owner authorized web research for definitions in this build run. Without this statement, read no web page and use the rule "A web search that fails or that the run cannot do" of the section "Content not found". With this statement, search only for the definition of a term. Send no content of the database and no local path to a web service.

## Commands

Run each command as `RUN kb/ontology.py --db DB COMMAND ...` or `RUN kb/passages.py COMMAND ...`. `RUN` is the start of each command: the value of the input `command`. When the step gives no input `command`, `RUN` is `uv run python -B` with the repository root as the current folder. In a project with a bound runtime, `RUN` is then `uv run python -B "PROJECT/.engineering-skills/run.py"`, with `PROJECT` as the path of the project folder. The paths `kb/...` and `skills/...` of this file belong to the package folder: the value of the input `runtime` (in a bound project, a path that starts in the project folder), else the repository root, or the folder `runtime_path` of `PROJECT/.engineering-skills/binding.json`.


1. **Entities and meanings**

For each entity that step `terms` found, write one `kb_entity` record and one meaning per domain. Take the definition from the cited span: first from a passage of the domain source (`authority` `domain_passage`), then from a domain reference (`domain_reference`), then from a general reference (`general_reference`, with title, URI, revision and locator). Load the records with `load` (lists `entities`, `meanings`, `forms`).

Tests of a definition before you write it:

- The quoted text says what the entity is or what it does. A sentence that only uses or mentions the term gives the definition `""`.
- The quoted text is readable without the sentence before it. A quote that starts with "We", "It", "This" or "These" passes only when its referent stands in the quote.
- The quoted text is a complete statement or a complete noun phrase. A fragment such as "to provide functionality to other nodes" gives the definition `""`.


2. **Meaning without definition to defined meaning**

When a source gives the definition of a meaning without definition, add a new meaning with a new ID, the defining text and its citation. Attach the forms to it. Then set `valid_until` of the meaning without definition and load the records again. Change no definition in place.


3. **Several meanings of one form**

Keep one form record and attach it to each meaning. Run `closure --defects OUT/work/meanings/closure.json`. Run `RUN kb/build.py meaning-batches --db DB --out OUT`. Each file `OUT/work/meanings/batches/batch-N.json` gives the passage text of each ambiguous occurrence and the definitions of its meanings. For each occurrence, read this text. Compare the use of the form in this text with the definition of each meaning of the form. Choose the meaning whose definition the text uses. When the passage text selects no meaning, read the passages before and after it in the same section. Write the choice with `load` (list `occurrences`: `occurrence_id`, `passage_id`, `written_form`, `language` and `method` of the stored occurrence, and the chosen `meaning_id`). A choice from the document or from the domain alone is no choice from the passage text. An occurrence whose texts select no meaning keeps no `meaning_id`. Load it with `candidate_meaning_ids` (the meanings that fit, or `[]`) and `review_reason`. The reason names the passages that you read and says what is missing in them. The words `pending_context`, `ambiguous` and `unresolved` alone are no reason.


4. **Vocabulary**

Attach the forms to the meaning: one canonical form per language (the singular of a noun), synonyms, abbreviations, acronyms, inflections, variants, misspellings. A form of another language attaches to the meaning of the same entity, with its language tag. The agent writes no second entity and no second meaning for a translation of a term.


5. **Missing definitions**

For each missing definition, search for the defining text in this order, and stop at the first source that defines the term:

- The passages of each document of the source list, not only the documents that cite the entity. Cite the passage (`authority` `domain_passage`).
- A domain reference: a work of the domain that a source names, for example the specification of a vocabulary that a source uses (`authority` `domain_reference`). Write the citation of the domain reference (`reference_title`, `reference_uri`, `reference_edition`, `reference_locator`) and no `passage_id`. A domain reference that the run reads from the web follows the paragraph "Web research" of the section "Inputs".
- A reference work, by web search (`authority` `general_reference`). Read the page. Copy the defining text of the page into `definition` without a change. Write the citation of the reference work and no `passage_id`. Write the license record of the page.

The found definition must describe the thing that the sources name: the same genus and the same instances. A definition of another thing gives no meaning of this entity. Add the found definition by item 2 "Meaning without definition to defined meaning" for a meaning without definition, or as the first meaning of an entity without definition. A term that no searched source defines keeps its meaning without definition: write one `open_work` entry for it (section "Content not found").


6. **Summaries**

Write a summary for each passage that a meaning cites (SKILL.md step 3.4). Load it with `load` (list `passages`: `passage_id`, `section_id` and `locator` of the stored passage, and `summary`; `load` fills the null `summary` of the stored row). The summary names the topic of the passage and the kind of statements in it. It restates no definition.


7. **Checks**

For each DoclingDocument file, run `RUN kb/passages.py support OUT/docling/ID.json --format docling --db DB --map MAP` and `RUN kb/passages.py quote-check OUT/docling/ID.json --format docling --db DB --map MAP`. Correct the citation or the definition of each listed meaning. Run `structure --defects OUT/work/meanings/structure.json` and correct `shared_canonical_label` and `entity_with_two_names`. Read `review.plural_canonical_label` and `review.phrase_form`.

## Output

- Rows in `db`: entities, meanings, forms, form attachments, resolved occurrences, passage summaries.
- Work files in `OUT/work/meanings/`, with the license records in `OUT/work/meanings/references.json`.
- The marker file. Write it last, once, with the keys `step` (`"meanings"`), `producer`, `finished_on`, `commands`, `files`, `counts` (output of `counts`) and `open_work` (list of `{"check", "item", "reason"}`, with the optional key `passages`).

## Stop rule

Stop when each row of these lists has a correction or a covering `open_work` entry:

- `quote-check` and `support`: each listed meaning.
- `closure`: `unresolved_occurrence`, `ambiguous_occurrence`, `entity_without_definition`, `marked_meaning`, `meaning_without_label`.
- `coverage`: `cited_passage_without_summary`.
- `structure`: `shared_canonical_label`, `entity_with_two_names`.

Then write the marker file. `kb/build.py` runs the `closure`, `coverage` and `structure` lists again after the marker file. It records each row without a covering entry as open work of the build and continues with the next step.

## Content not found

Each record that you cannot complete stays in the database: the meaning without definition, the entity without definition, the occurrence without `meaning_id`. Withdraw no such record and force no value into it.

- A term that a source names and that no searched source defines: meaning without definition, definition `""`. `closure` keeps it open in `marked_meaning`. Write no filler text and no explanation into a definition. Write one `open_work` entry per meaning: `{"check": "marked_meaning", "item": MEANING_ID, "passages": [...], "reason": ...}`. The reason names the documents and the reference works that you searched. For an entity without meaning, use the check `entity_without_definition` and the entity ID.
- An ambiguous occurrence whose texts select no meaning: load the occurrence with `candidate_meaning_ids` and `review_reason` (item 3). `closure` then gives it in `review.occurrence_without_choice`.
- A web search that fails or that the run cannot do: the reason of the entry names the reference works that you could not search.
- A meaning that `support` or `quote-check` lists and that you cannot correct: one `open_work` entry with the check name (`support` or `quote-check`) and the meaning ID.
- Each entry names one row by its item key. An entry that names a count or a group of rows covers no row.

## Producer

Write the ID of the model that did the work into the key `producer` of the marker file. The records of the database hold no producer field.

## Exclusions

- Open no database except the file of `db`.
- Run no `reason` command. Run no `gate` command. Change no `checks.json` and no check code. Make no git commit.
- Cite no title, heading, table of contents, front matter or site navigation as the support of a definition.
- Write no definition from model memory. Each definition comes from a passage, a domain reference or a reference work that you read, with its citation.
- Cite no search result snippet as a definition. Read the page of the reference work.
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
               "definition_kind": "textual",
               "authority": "domain_passage", "passage_id": "psg:OC-S026:0012"}],
 "forms": [{"meaning_id": "m-oc-class-1", "written_form": "class", "language": "en", "form_type": "canonical"},
           {"meaning_id": "m-oc-class-1", "written_form": "classes", "language": "en", "form_type": "inflection"}]}
```

A meaning without definition `m-oc-reasoner-1` of the entity `oc:Reasoner` cites the passage `psg:OC-S031:0007`, which names the term. No passage of the source list defines the term. The coordinator states the web research authorization of the owner. The Wikipedia page "Semantic reasoner" defines the term. The agent reads the page and loads the new meaning with its forms:

```json
{"meanings": [{"meaning_id": "m-oc-reasoner-2", "entity_id": "oc:Reasoner", "domain_id": "ontology-engineering",
               "definition": "DEFINING TEXT OF THE PAGE", "definition_kind": "textual",
               "authority": "general_reference",
               "reference_title": "Semantic reasoner", "reference_uri": "https://en.wikipedia.org/wiki/Semantic_reasoner",
               "reference_edition": "REVISION_ID", "reference_locator": "lead section, paragraph 1"}],
 "forms": [{"meaning_id": "m-oc-reasoner-2", "written_form": "reasoner", "language": "en", "form_type": "canonical"},
           {"meaning_id": "m-oc-reasoner-2", "written_form": "reasoners", "language": "en", "form_type": "inflection"}]}
```

Then the agent loads the stored record of the meaning without definition with the date in `valid_until`. `load` fills the null `valid_until` and keeps the other columns:

```json
{"meanings": [{"meaning_id": "m-oc-reasoner-1", "entity_id": "oc:Reasoner", "domain_id": "ontology-engineering",
               "definition": "", "definition_kind": "textual",
               "authority": "domain_passage", "passage_id": "psg:OC-S031:0007", "valid_until": "2026-12-10"}]}
```

The agent writes this record into `OUT/work/meanings/references.json`:

```json
{"reference_uri": "https://en.wikipedia.org/wiki/Semantic_reasoner", "reference_edition": "REVISION_ID",
 "license": "CC BY-SA 4.0", "license_uri": "https://creativecommons.org/licenses/by-sa/4.0/"}
```

An ambiguous occurrence `occ-0006be98f6d2cdd328443b0a` in the passage `psg:OC-S022:0003`: the passage and its neighbor passages select no meaning of the form. The agent loads the stored occurrence again with these two fields:

```json
{"candidate_meaning_ids": [],
 "review_reason": "Read psg:OC-S022:0002, psg:OC-S022:0003 and psg:OC-S022:0004. They use the form in a list of names and state no property of its meanings."}
```

The field names are the column names of `kb/ontology.sql`. Read them there before the first `load`.
