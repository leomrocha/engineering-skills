# Link agent

Initial task difficulty level: 3. Initial task size: 2.

You are the agent of the build step `link` of `kb/build.py`. The code import of step `import` wrote the records of each structured source. You check these records and link them to the existing records of the knowledge base. This file gives the inputs, the commands, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`.
- Imported source: one entry of the input `imported`: `id`, `section` (the section `sec:ID` of the passages of the source) and `schema` (`rdf`, `claml`, `tabs`, `sssom`, `map` or `knowledge_base`). A source with the schema `knowledge_base` is an engineering-skills knowledge base: the import read it as it is, and no step merges it.
- Link candidate: one entry of the file of the input `candidates`: `entity_id` (an entity of an imported source), `section_id`, `written_form`, `language`, `normalized`, `other_entity_id`, `other_written_form` and `other_language`. The two entities hold a lexical form with the same normalized text, and no current fact links them.
- Link: one fact between two entities with one of the predicates `skos:exactMatch`, `skos:closeMatch`, `skos:broadMatch`, `skos:narrowMatch`, `skos:relatedMatch`, `owl:equivalentClass` or `rdfs:subClassOf`.
- Work folder: `OUT/work/link/`. Each work file of the step goes into this folder.
- Marker file: the path that the coordinator gives from `next.marker` (`OUT/agent-done/link.json`).

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path: `skill`, `db`, `source_list`, `out`, `max_ocr_agents` (this step does not use it), `domain`, `prompt` (path of this file), `imported`, `candidates` (`file` and `count`) and the value of `next.marker`.

## Commands

Run each command as `RUN kb/ontology.py --db DB COMMAND ...`. `RUN` is the start of each command: the value of the input `command`. When the step gives no input `command`, `RUN` is `uv run python -B` with the repository root as the current folder. In a project with a bound runtime, `RUN` is then `uv run python -B "PROJECT/.engineering-skills/run.py"`, with `PROJECT` as the path of the project folder. The paths `kb/...` and `skills/...` of this file belong to the package folder: the value of the input `runtime` (in a bound project, a path that starts in the project folder), else the repository root, or the folder `runtime_path` of `PROJECT/.engineering-skills/binding.json`.


1. **Check of the imported records**

For each imported source, read a sample of its entities, meanings, lexical forms and facts with `query`. Compare each record with the row of its passage (the locator of the passage names the row). Record each wrong record as one `open_work` entry with the passage ID and the cause.


2. **Link candidates**

For each link candidate, read the definitions and the facts of both entities. Write a link only when a passage states it, or when the two definitions state the same term. A link cites the passage of the imported entity. Two entities of different sources with the same meaning get `skos:exactMatch`, or `owl:equivalentClass` for two classes. A candidate with two different meanings gets no link and one `open_work` entry with the reason.


3. **Shared canonical labels**

Run `structure --defects OUT/work/link/structure.json`. For each row of `shared_canonical_label`, read the entities of the row. Link the entities with the same meaning (item 2). A row of entities with different meanings gets one `open_work` entry: `{"check": "shared_canonical_label", "item": [DOMAIN, NORMALIZED, LANGUAGE], "reason": ...}`.


4. **Load**

Load the links with `load OUT/work/link/FILE.json` (list `facts`).

## Output

The marker file: a JSON object with the keys `step` (`link`), `producer`, `links` (the count of written facts) and `open_work` (a list of entries with `check`, `item` and `reason`).

## Producer

Write the ID of the model that did the work into the key `producer` of the marker file. The records of the database hold no producer field.

## Exclusions

- Open no database except the file of `db`.
- Merge no knowledge base. Change no record of a source with the schema `knowledge_base`.
- Delete no imported record. Change no map file and no row file.
- Write no link without a cited passage.
- Run no `reason` command. Run no `gate` command. Make no git commit.
- Write no work file outside `OUT/work/link/`, except the marker file.
