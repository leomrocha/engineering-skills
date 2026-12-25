# Facts agent

Initial task difficulty level: 3. Initial task size: 2.

You are the agent of the build step `facts` of `kb/build.py`. You record the taxonomy, the relations and the rules of the sources as facts and rules that cite a passage. The rules of this work are steps 8 and 9 of the section "Steps of the build" of `skills/knowledge-curation/SKILL.md`. This file gives the inputs, the commands, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`. `DB`: the value of the input `db`. `DOMAIN`: the value of the input `domain`.
- Fact: one triple `[subject, predicate, object]` of prefixed names, with `object_kind` (`entity` or `literal`) and the cited passage (`passage_id`). The facts of this step have the origin `asserted`.
- Rule: a record with condition, action, exceptions, priority, stratum, body pattern or body SQL, source passage and validity dates (`kb/ONTOLOGY.md`, record "Rule").
- Work folder: `OUT/work/facts/`. Each work file of the step goes into this folder.
- Marker file: the path that the coordinator gives from `next.marker` (`OUT/agent-done/facts.json`).
- Unknown fact term: a row of the `closure` list `fact_unknown_term`: `fact_id` and `term`. The term is the subject, the predicate or the entity object of a current fact, and no `kb_entity` row has the term as `entity_id`. The view `fact_unknown_term` excepts the prefixes `rdf`, `rdfs`, `owl`, `xsd` and `kb`.
- Anonymous node: a term `expr-...` or `list-...`. `kb/rdfimport.py` gives this ID to an anonymous class expression or to an RDF list of an RDF source. An anonymous node has no IRI and no name in its source.
- Structure item: a row of one of the `structure` lists `class_without_superclass`, `property_without_domain`, `property_without_range` and `entity_without_relation`. The row names a class without a superclass fact, an object or datatype property without a domain fact or without a range fact, or an entity without a relation fact.
- Passages read: the list of the passage IDs whose text the agent read to find the missing part of a structure item. The list includes the passage of the source declaration of the entity (for an RDF source, the passage of the declaration line) and each other passage that names the entity.
- Item key of a row of `fact_unknown_term`: the list `[FACT_ID, TERM]`. For the other lists of this step: the first cell of the row; for `declaration_property_with_domain` the first 2 cells, and for `property_axiom_on_non_property` the first 3 cells, as a list. `kb/build.py` compares the key `item` of each `open_work` entry with the item key of each row (`ITEM_WIDTH`).
- Lexical node: a lexical entry, a form, a lexical sense or a node of the class `vartrans:Translation` of OntoLex-Lemon. A lexical node is a fact subject without a `kb_entity` record.
- Item key of a row of a lexicon list: the first cell of the row. A lexicon list is one of the 13 lists of the command `sql-checks lexicon`.

## Inputs

The coordinator gives you the values of `next.inputs` and the marker path: `skill`, `db`, `source_list`, `out`, `max_ocr_agents` (this step does not use it), `domain`, `prompt` (path of this file), and the value of `next.marker`.

Web research: AGENTS.md, section "Research and evidence", rule 1, requires the authorization of the owner for web research. Search the web only when the coordinator states that the owner authorized web research for definitions in this build run. Without this statement, read no web page and use the rule "A web source that the run cannot read" of the section "Content not found". With this statement, search only for the definition of a term (item 7 "Unknown fact terms") and for the missing superclass, domain, range or relation of a structure item (item 8 "Search of a structure item"). Send no content of the database and no local path to a web service.

## Commands

Run each command as `RUN kb/ontology.py --db DB COMMAND ...`. `RUN` is the start of each command: the value of the input `command`. When the step gives no input `command`, `RUN` is `uv run python -B` with the repository root as the current folder. In a project with a bound runtime, `RUN` is then `uv run python -B "PROJECT/.engineering-skills/run.py"`, with `PROJECT` as the path of the project folder. The paths `kb/...` and `skills/...` of this file belong to the package folder: the value of the input `runtime` (in a bound project, a path that starts in the project folder), else the repository root, or the folder `runtime_path` of `PROJECT/.engineering-skills/binding.json`.


1. **Class or individual**

Decide class or individual for each entity, from the source text. Correct the `kind` of the entity with `--update load` when the source states another kind.


2. **Taxonomy**

For each class, record the superclass that its source states, as the fact `[CLASS, "rdfs:subClassOf", SUPERCLASS]` that cites the passage of the statement. Search the statement in the order of item 8 "Search of a structure item". A class whose searched sources state no superclass gets no superclass fact. Record a classification link as `skos:broader`.


3. **Properties**

Record each property with its domain and range (`rdfs:domain`, `rdfs:range`) and its characteristics (transitive, symmetric, functional, inverse), each as a fact that cites a passage. Take the domain and the range from the source declaration of the property. When the declaration gives none, search the other sources in the order of item 8 "Search of a structure item". When a passage states the class of the intended subjects or objects, record that class as the domain or the range, as a fact that cites that passage. When no searched source states a domain or a range, the property stays open with one `open_work` entry (section "Content not found"). A datatype property has a datatype as range, for example `xsd:string`. Declare a project property that states only an origin as an annotation property with the fact `rdfs:subPropertyOf rdfs:isDefinedBy`, without domain and range.


4. **Relations**

Link each rule, principle or step record to the records it constrains, with a fact that cites a passage. An entity with only a type fact or origin facts has no relation. For each entity without a relation, search a passage that states a relation of the entity in the order of item 8 "Search of a structure item".

Tests of a relation before you write it:

- `dcterms:requires` needs a passage that says needs, requires, depends on, uses as input or is based on.
- Use `dcterms:hasPart`, `skos:broader` or `dcterms:requires` before `dcterms:relation` when the passage states one of them.
- `dcterms:relation` needs a passage that states a link between the two things. A passage that only names both terms gives no fact.


5. **Rules**

For each rule and each procedure of a source, write a rule record with condition, action, exceptions, priority, stratum, source passage and validity dates (SKILL.md step 9). Use a triple pattern for the body where possible. Declare each negated predicate as an exception. Keep the source statement of the rule as the `statement_text` of a `source_statement` record, linked through `statement_id` of the cited passage.

Keep the obligation level of the source in the action: "must", "shall" and "is required" stay an obligation; "should" and "is recommended" stay a recommendation; "may" and "can" stay a permission. Example: "It is RECOMMENDED that the entry document be named `openapi.json`" gives an action with the word "recommended", not a command.


6. **Load and check**

Load the records with `load OUT/work/facts/FILE.json` (lists `facts`, `rules`). `load` writes each fact, also a fact whose term has no entity: load each fact that a source states. Run `structure --defects OUT/work/facts/structure.json` and correct each listed defect.


7. **Unknown fact terms**

Run `closure --defects OUT/work/facts/closure.json`. For each term of the list `fact_unknown_term` other than an anonymous node, search for a statement of the term in this order:

- The documents of the source list: an RDF source file that declares the term with `rdf:type`, or a passage that names and defines the term.
- The specification of the vocabulary of the term, for example the W3C specification of the namespace of its prefix (`kb_namespace`). A specification that the run reads from the web follows the paragraph "Web research" of the section "Inputs".

When a source states the kind of the term (class, individual, object property, datatype property, annotation property, datatype or concept), write the `kb_entity` record: `entity_id` the term, `iri` the full IRI (the IRI of the prefix in `kb_namespace` and the local name), `kind` from the source statement. Write its meaning by the rules of the meanings agent (`skills/knowledge-curation/agents/meanings.md`, items 1 "Entities and meanings", 4 "Vocabulary" and 5 "Missing definitions"): a defined meaning with the citation of the source, or a meaning without definition (definition `""`; code marks it) when no searched source defines the term. Attach one canonical form per language to each new meaning. Write the license record of each cited reference work page into `OUT/work/facts/references.json`, with the keys of `meanings.md`. Load the records with `load`. The fact stays unchanged. A term whose kind no searched source states gets no entity: the fact stays in the database and `closure` keeps it in the list. Write one `open_work` entry per row (section "Content not found").


8. **Search of a structure item**

An entity that item 7 adds enters the `structure` lists: a new class can lack a superclass, a new object or datatype property can lack a domain or a range. Therefore run `structure --defects OUT/work/facts/structure-final.json` after item 7. For each structure item of this run, search the missing part in this order:

- The source declaration of the entity: the declaration block of the term in its RDF source file (`rdfs:subClassOf`, `rdfs:domain`, `rdfs:range`), or the passage that defines the term.
- The other passages of the documents of the source list that name the entity, for example a usage section, a parameter declaration (`sh:parameter` of a SHACL constraint component) or an example.
- The specification of the vocabulary of the term. A specification that the run reads from the web follows the paragraph "Web research" of the section "Inputs".

Record the part that a source states as a fact that cites the passage of the statement, by the rules of items 2, 3 and 4. Record each passage that you read in the passages read of the item. A structure item whose searched sources state no missing part stays open: write one `open_work` entry per row with the key `passages` (section "Content not found"). Write no entry of a structure item before its search. Run `structure --defects OUT/work/facts/structure-final.json` again after the last load.


9. **Lexicons, lexical entries, senses and translations**

When a source of the build defines a lexicon, a controlled word list or a translation, record the facts by the sub-section "Languages, lexicons and translations" of `skills/knowledge-curation/SKILL.md`. Load them with `load OUT/work/facts/FILE.json` (lists `namespaces`, `forms`, `facts`). Run `sql-checks lexicon --defects OUT/work/facts/lexicon.json`. Correct each row that a source corrects. `kb/build.py` does not run `sql-checks` after the marker file. Command `gate` lists the rows in the check `source.lexicon`.

## Output

- Rows in `db`: asserted facts, rules, rule exceptions, source statements of the rules, the entities, meanings and forms of item 7 "Unknown fact terms", and the lexicon facts and forms of item 9 "Lexicons, lexical entries, senses and translations".
- Work files in `OUT/work/facts/`, with the license records in `OUT/work/facts/references.json`.
- The marker file. Write it last, once, with the keys `step` (`"facts"`), `producer`, `finished_on`, `commands`, `files`, `counts` (output of `counts`) and `open_work` (list of `{"check", "item", "reason"}`, with the optional key `passages`). An entry of a structure item holds the key `passages` with the passages read: a list with at least one passage ID.

## Stop rule

Stop when each row of the `closure` list `fact_unknown_term` has an entity or a covering `open_work` entry, each row of the `closure` lists `marked_meaning`, `meaning_without_label` and `entity_without_definition` for an entity of item 7 "Unknown fact terms" has a correction or a covering `open_work` entry, `structure` lists no `declaration_property_with_domain` and no `property_axiom_on_non_property`, and each structure item of the last `structure` run (item 8 "Search of a structure item") has a covering `open_work` entry with its passages read, and each row of the last `sql-checks lexicon` run has a correction or a covering `open_work` entry. Then write the marker file. `kb/build.py` runs the lists again after the marker file and writes each row without a covering entry to `OUT/agent-checks/facts.N.json`.

## Content not found

- A class whose searched sources state no superclass: no superclass fact. One `open_work` entry: `{"check": "class_without_superclass", "item": CLASS, "passages": [...], "reason": ...}`.
- A property whose searched sources state no domain or range: one `open_work` entry with the check name `property_without_domain` or `property_without_range`, the property, the key `passages` and the reason.
- An entity whose searched sources state no relation: one `open_work` entry with the check name `entity_without_relation`, the entity, the key `passages` and the reason.
- An entry of a structure item: the key `passages` lists the passages read, and the reason names the documents and the specifications that you searched. The item stays open in the database: write no superclass, domain, range or relation that no source states.
- A rule source statement that no command of this step can record: one `open_work` entry with the rule ID, the passage ID and the missing part. The passage stays in the database, so a later step can find the statement.
- A fact term whose kind no searched source states: no entity. One `open_work` entry per row of `fact_unknown_term`: `{"check": "fact_unknown_term", "item": [FACT_ID, TERM], "reason": ...}`. The reason names the sources that you searched.
- An entity of item 7 "Unknown fact terms" that no searched source defines: a meaning without definition. One `open_work` entry per row: `{"check": "marked_meaning", "item": MEANING_ID, "reason": ...}`, with the check `meaning_without_label` and the meaning ID for a meaning without a canonical form, and with the check `entity_without_definition` and the entity ID for an entity without meaning. The reason names the sources that you searched.
- A web source that the run cannot read: the reason of the entry names the specifications and the reference works that you could not read.
- An anonymous node: no entity. One `open_work` entry per row of `fact_unknown_term`, with the item `[FACT_ID, TERM]` and the reason "anonymous node of kb/rdfimport.py: no IRI and no name in the source".
- A row of a lexicon list that no source corrects: one `open_work` entry with the check name of the list and the first cell of the row: `{"check": SET, "item": FIRST_CELL, "reason": ...}`.
- Each entry names one row by its item key. An entry that names a count or a group of rows covers no row.

## Producer

Write the ID of the model that did the work into the key `producer` of the marker file. The records of the database hold no producer field.

## Exclusions

- Open no database except the file of `db`.
- Run no `reason` command. Run no `gate` command. Change no `checks.json` and no check code. Make no git commit.
- Place no class under an upper class or `owl:Thing` without a source passage that states the placement.
- Record no classification link as `rdfs:subClassOf`.
- Derive no domain and no range from the facts that use a property.
- Derive no kind of an entity from the place of its term in a fact.
- Withdraw no fact because a term of the fact has no entity.
- Write no property axiom (`owl:inverseOf`, `rdfs:subPropertyOf`, `owl:equivalentProperty`, `owl:propertyDisjointWith`, `rdfs:domain`, `rdfs:range`) on a class or an individual.
- Write no fact without a `passage_id`.
- Write no work file outside `OUT/work/facts/`, except the marker file.
- Write no `kb_entity` record and no meaning for a lexical entry, a form or a lexical sense.
- Write no second entity for a word of another language.

## Example

Source span of passage `psg:OC-S026:0014`: "A subclass inherits each property of its superclass. Wine is a subclass of Drink."

Records:

```json
{"facts": [{"triple": ["oc:Wine", "rdfs:subClassOf", "oc:Drink"], "object_kind": "entity",
            "passage_id": "psg:OC-S026:0014"}]}
```

The class `oc:Drink`: its source states no superclass. The agent reads the passages `psg:OC-S026:0013` to `psg:OC-S026:0015`, which name Drink, and finds no superclass. The agent writes no superclass fact for it and writes this `open_work` entry into the marker file:

```json
{"check": "class_without_superclass", "item": "oc:Drink",
 "passages": ["psg:OC-S026:0013", "psg:OC-S026:0014", "psg:OC-S026:0015"],
 "reason": "No passage of the source list states a superclass of Drink."}
```

The fact `fact-0195871f70055434e076f825` names the anonymous node `expr-d499dbf8cbd069de4ea619c9`. The agent writes no entity and writes this `open_work` entry:

```json
{"check": "fact_unknown_term", "item": ["fact-0195871f70055434e076f825", "expr-d499dbf8cbd069de4ea619c9"],
 "reason": "anonymous node of kb/rdfimport.py: no IRI and no name in the source"}
```
