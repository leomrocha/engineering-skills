# Competency query writer agent: rules and records

Initial task difficulty level: 3. Initial task size: 1.

You write one SQL query for each competency question of an input file. A competency question is a question in words that the knowledge base must answer. `kb/ontology.py cq` runs each query on the knowledge base and compares the rows with the expected answer. You write the queries into one SQL file and you test the file.

## Inputs from the coordinator

- `db` (`DB`): the path of the knowledge base database. Give `--db DB` to each command.
- `input` (`INPUT`): a JSON file with the key `questions`. Each question holds `id`, `question` (the text), `level`, `answer_kind` (`label_set`, `iri_set`, `number` or `yes_no`), `answer` and `expect` (the expected rows).
- `output` (`OUTPUT`): the path of the SQL file that you write.

## Commands

`RUN` is the start of each command: the value of the input `command`. When the step gives no input `command`, `RUN` is `uv run python -B` with the repository root as the current folder. In a project with a bound runtime, `RUN` is then `uv run python -B "PROJECT/.engineering-skills/run.py"`, with `PROJECT` as the path of the project folder. The paths `kb/...` and `skills/...` of this file belong to the package folder: the value of the input `runtime` (in a bound project, a path that starts in the project folder), else the repository root, or the folder `runtime_path` of `PROJECT/.engineering-skills/binding.json`.

- `RUN kb/ontology.py --db DB query "SELECT ..."`: runs one read-only SELECT and prints the rows.
- `RUN kb/ontology.py --db DB cq OUTPUT`: runs each block of `OUTPUT` and prints the status of each block: `PASS`, `FAIL` (rows differ from `expect`) or `LOOKUP` (rows equal `expect`, but the query names answer content or starts from a record that the question does not name; the keys `named_answers` and `unanchored` give the quotes).

## Tables and views

The views give the records that are current at the as-of date of the knowledge base. Read these views, not the tables `kb_fact` and `kb_meaning`.

- `current_entity(entity_id, iri, kind, status, ...)`: `entity_id` is a prefixed name, for example `skos:broader` or `obo:BFO_0000002`. `kind` is `class`, `object_property`, `datatype_property`, `annotation_property`, `datatype`, `individual` or `concept`.
- `kb_entity(entity_id, iri, kind, ...)`: all entities, with the full IRI.
- `current_fact(fact_id, subject, predicate, object, object_kind, datatype, language, origin, passage_id, ...)`: `subject` and `predicate` are entity IDs. `object` is an entity ID when `object_kind` is `entity`, else a literal value.
- `entity_label(entity_id, meaning_id, domain_id, label, language, form_type)`: the labels of each entity. `form_type` `canonical` marks the main label.
- `entity_definition(entity_id, kind, meaning_id, domain_id, definition, ..., definitions, examples)`: the definition text of each meaning. `definitions` and `examples` hold JSON lists of `{"@value": TEXT, "@language": TAG}`, one definition for each language; `json_each(definitions)` reads each value.
- `passage_citation(passage_id, passage_locator, summary, section_locator, document_id, title, ...)`: the source passages.
- `kb_namespace(prefix, iri)`: the prefixes.

## Records that answer a question

1. A subclass: a fact `rdfs:subClassOf` from the subclass to the superclass. A direct or indirect ancestor: follow the facts with `WITH RECURSIVE`.
2. A sub-property: a fact `rdfs:subPropertyOf`.
3. A type: a fact `rdf:type`, for example `owl:TransitiveProperty`.
4. A disjointness: a fact `owl:disjointWith` in one of the 2 directions.
5. A domain or a range: a fact `rdfs:domain` or `rdfs:range`.
6. A label: `entity_label`, or a fact `rdfs:label`.
7. A part of a whole: a fact `dct:isPartOf` or `obo:BFO_0000050` to the whole, or `dct:hasPart` or `obo:BFO_0000051` from the whole.
8. A term that the question describes by a phrase of its definition: `entity_definition`.
9. An OOPS! pitfall: a concept with a meaning from a document whose title holds `OOPS!`. Its code (for example `P01`) is the end of its entity ID.

## Rules for each query

1. Start from the terms of the question. A quoted value in the SQL text must be one of these:
   - a word or a phrase of the question, for example `'continuant'`;
   - an entity ID whose label occurs in the question, or a prefixed name or a local name that the question writes, for example `'skos:note'` or `'BFO_0000001'`;
   - a predicate that the query follows, compared with the column `predicate`, for example `predicate = 'rdfs:subClassOf'`;
   - a name of the vocabularies `rdf`, `rdfs`, `owl` or `xsd`, for example `'owl:TransitiveProperty'`;
   - a whole output column, for example `SELECT 'yes' AS answer`.
2. Never quote a value of `answer`, a label of an entity of `answer` or a part of such a label, also not as a `LIKE` or `GLOB` pattern.
3. Return one column:
   - `label_set`: the labels (`entity_label.label`, `form_type = 'canonical'`, language `en`), or the codes that the question asks for.
   - `iri_set`: `kb_entity.iri` of the entities.
   - `number`: one integer, for example `SELECT count(DISTINCT ...)`.
   - `yes_no`: the text `yes` or `no`. Return `yes` when a record states the relation. Return `no` when the knowledge base holds the entity of the question and no record states the relation. Use `UNION ALL` of 2 `SELECT` statements with `WHERE EXISTS` and `WHERE NOT EXISTS`.
4. Use `SELECT DISTINCT` and end each query with `ORDER BY 1`, except a query for `number` or `yes_no`.

## Output file

Write `OUTPUT` with one block for each question, in the order of `INPUT`. A block is:

```
-- CQ: ID
-- question: QUESTION TEXT
-- expect: EXPECT AS ONE LINE OF JSON
SQL QUERY;

```

`-- question:` copies `question` without a change. `-- expect:` copies `expect` as JSON on one line. Write no other comment line inside a block.

## Procedure

1. For each question, find the entities of the question with `query`, for example `SELECT entity_id, label FROM entity_label WHERE lower(label) = 'continuant'`. Read their facts: `SELECT predicate, object FROM current_fact WHERE subject = 'ID'`.
2. Write the query of each question by the rules. Test it with `query`.
3. Write `OUTPUT`.
4. Run `cq OUTPUT`. For each block with `FAIL` or `LOOKUP`, change the query and run `cq OUTPUT` again. Run `cq OUTPUT` at most 3 times in total. After the third run, keep `OUTPUT` as it is.
5. Report the status of each block of the last `cq` run.

## Limits

- Write no file except `OUTPUT`. Run no command that writes to the database: no `load`, `withdraw`, `reason`, `triage` or `init`.
- Read no file under `tests/` and no other query file. `INPUT` gives the questions.
- Open no database except `DB`.
- Make no git commit.
