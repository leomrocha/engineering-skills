# Ontology layer of the SQLite knowledge base

The ontology layer extends the statement layer (`schema.sql`). Schema: `ontology.sql`. Code: `ontology.py` (records, queries, export), `reasoning.py` (forward-chaining engine), `owl2rl.py` (OWL 2 RL rules). Commands run from the package root. All commands except `check-owl` use the Python standard library only.

## Records

1. **Source passage** (`source_passage`). A cited part of one `document_section`. Stable ID. Fields: section, optional statement, ordinal, locator, own-word `summary`, optional `span_sha256` (SHA-256 of the source span, for edition comparison). A passage holds no verbatim source text.
2. **Domain** (`domain`). A field of use of a meaning. Tree through `parent_domain_id`. Domain `general` always exists. A domain can link to a `subject` of the statement layer.
3. **Entity** (`entity`). The thing that a meaning designates. Kinds: `class`, `individual`, `object_property`, `datatype_property`, `annotation_property`, `datatype`, `concept`. Status `active` or `deprecated`, with `replaced_by` and validity dates.
4. **Meaning** (`meaning`). One sense of an entity in one domain, with one definition. `definition_kind` is `textual` or `logical`. `authority` gives the source order: `domain_passage`, `domain_reference`, `general_reference`. A meaning cites a passage, or a general reference with title, URI, edition and locator.
5. **Lexical form** (`lexical_form`, `meaning_form`). A written form with its language and normalized form. `meaning_form` attaches a form to a meaning with a type: `canonical`, `synonym`, `abbreviation`, `acronym`, `inflection`, `variant`, `misspelling`. One form can attach to several meanings in several domains.
6. **Occurrence** (`entity_occurrence`). One result of named entity recognition: a form found in a passage, with offsets and method (`parser`, `pattern`, `statistical`, `language_model`, `manual`). `meaning_id` stays null until the meaning is resolved.
7. **Fact** (`fact`). One triple: subject, predicate, object, `object_kind` (`entity` or `literal`), datatype, language. An asserted fact cites a passage. A derived fact names its reasoning run. Fact ID: `fact-` and 24 hex digits of the SHA-256 of subject, predicate, object and object kind. Terms are prefixed names (`prefix:local`); `namespace` maps prefixes to IRIs.
8. **Rule** (`inference_rule`, `rule_exception`). Fields: kind (`owl2rl`, `kb`, `case`), stratum, priority, condition and action in own words, head predicate, body pattern, body SQL, source passage, status, validity dates. `case` rules are the Boolean rules of `rule_version`; `knowledge.py infer` executes them. `rule_exception` declares each predicate that a rule negates, with a description and an optional passage.
9. **Trace** (`fact_trace`, `fact_premise`). For each derived fact: rule ID and version, run, round, and the ordered premise fact IDs.
10. **Edition watch** (`edition_watch`). For each document: where and how the publisher announces a new edition, last check date, last seen edition.
11. **Release** (`ontology_release`). SHA-256 over all rows of the ontology tables, with author and reviewer. Author and reviewer must differ.

## Migration of the statement layer

`python -B kb/ontology.py init` creates the tables and copies the statement layer. A repeated run inserts nothing.

| Statement layer | Ontology layer |
|---|---|
| `source_statement` | `source_passage` `psg:STATEMENT_ID`, summary = statement text |
| `subject` | `domain` with the same ID and parent |
| statement with `term_alias` rows | `entity` `kb:STATEMENT_ID` (kind `concept`) and `meaning` `mng:STATEMENT_ID`; domain = lowest subject ID of the statement, else `general` |
| `term_alias` | `lexical_form` and `meaning_form`. Type rule: an upper-case token of up to 10 characters is `abbreviation`; the first other form per language is `canonical`; the rest are `synonym` |
| `rule_version` and `rule_premise` | `inference_rule` of kind `case` |

`statement_relationship` and `subject_alias` stay in the statement layer.

## Rules and reasoning

1. A rule body is one read-only SELECT over the view `active_fact`. It returns `subject`, `predicate`, `object`, `object_kind` and `premises` (JSON array of fact IDs). SQL function `fact_id(s, p, o, kind)` gives the ID of a fact of the same batch. The loader checks each body with a read-only authorizer.
2. A pattern rule gives `body` (triple patterns, `?x` is a variable), `head`, optional `negated` groups and `filters` (`=`, `<>`). `reasoning.compile_pattern` writes the SQL. A variable in a subject or predicate position binds only to entity objects.
3. `reason --as-of DATE` deletes all derived facts and recomputes them. Facts and rules outside their validity dates at DATE are inactive. Strata run in ascending order. In one stratum, rules run in priority order until no rule adds a fact (fixed point). The first rule that derives a fact gives its trace.
4. Exceptions use stratified negation. Each negated predicate must be declared in `rule_exception`. A rule may negate a predicate only when every rule that can produce it (any rule with a null head predicate included) is in a lower stratum. Put curated rules with exceptions in stratum 1 or higher. Facts derived in a higher stratum are not closed under the rules of a lower stratum.
5. A rule that detects an inconsistency derives `(x, kb:violates, RULE_ID)` with a literal object. `reasoning_run.inconsistencies` counts them.
6. `explain FACT_ID` returns the derivation tree down to asserted facts, with the rule of each step and all source passages. View `fact_source_passage` gives the same passages. An asserted fact that is a premise cannot be deleted while derived facts exist.

## OWL 2 RL coverage

Source: OWL 2 Web Ontology Language Profiles (Second Edition), W3C Recommendation 2012-12-11, https://www.w3.org/TR/owl2-profiles/, section 4.3, tables 4 to 9. Loading needs the statement records of `owl2rl.source_seed()` (IDs `W3C-OWL2-RL-T4` to `W3C-OWL2-RL-T9`). Load them with `load-owl2rl` after the statement records exist.

1. Implemented (56): eq-sym, eq-trans, eq-rep-s, eq-rep-p, eq-rep-o, eq-diff1; prp-dom, prp-rng, prp-fp, prp-ifp, prp-irp, prp-symp, prp-asyp, prp-trp, prp-spo1, prp-eqp1, prp-eqp2, prp-pdw, prp-inv1, prp-inv2, prp-npa1; cls-nothing2, cls-int1, cls-int2, cls-uni, cls-com, cls-svf1, cls-svf2, cls-avf, cls-hv1, cls-hv2, cls-maxc1, cls-maxc2; cax-sco, cax-eqc1, cax-eqc2, cax-dw; scm-sco, scm-eqc1 (two rules), scm-eqc2, scm-spo, scm-eqp1 (two rules), scm-eqp2, scm-dom1, scm-dom2, scm-rng1, scm-rng2, scm-hv, scm-svf1, scm-svf2, scm-avf1, scm-avf2, scm-int, scm-uni.
2. `prp-trp`, `scm-sco` and `scm-spo` use a recursive CTE. The list rules walk `rdf:first` and `rdf:rest` with a recursive CTE and cite every list fact as a premise.
3. Not implemented: eq-ref, eq-diff2, eq-diff3, prp-ap, prp-spo2 (property chains), prp-adp, prp-key, prp-npa2, cls-thing, cls-nothing1, cls-maxqc1 to cls-maxqc4, cls-oo, cax-adc, dt-type1, dt-type2, dt-eq, dt-diff, scm-cls, scm-op, scm-dp.

## Commands

    python -B kb/ontology.py init
    python -B kb/ontology.py --db candidate.sqlite3 load records.json
    python -B kb/ontology.py --db candidate.sqlite3 load-owl2rl
    python -B kb/ontology.py --db candidate.sqlite3 reason --as-of 2026-12-07
    python -B kb/ontology.py explain FACT_ID
    python -B kb/ontology.py query "SELECT label,domain_id FROM entity_label WHERE label='class'"
    python -B kb/ontology.py cq questions.sql
    python -B kb/ontology.py closure
    python -B kb/ontology.py compare-editions OLD_EDITION_ID NEW_EDITION_ID
    python -B kb/ontology.py export-owl ontology.ttl
    python -B kb/ontology.py check-owl ontology.ttl
    python -B kb/ontology.py --db candidate.sqlite3 seal RELEASE_ID review.json
    python -B kb/ontology.py verify

`load` reads one JSON object with the optional lists `passages`, `domains`, `entities`, `meanings`, `forms`, `occurrences`, `facts`, `rules`, `edition_watch` and the object `namespaces`. The field names are the column names of `ontology.sql`. A form or occurrence gives `written_form` and `language`; a fact gives `triple`. An identical row is skipped. A changed row with an existing key fails.

## Passages and named entity recognition

`kb/passages.py` cuts a source representation into spans and finds lexical forms in them. It outputs offsets, locators and digests. It outputs no source text.

    python -B kb/passages.py cut SOURCE.html
    python -B kb/passages.py cut SOURCE.txt --format text --heading '^(\d+(\.\d+)*)\s'
    python -B kb/passages.py find SOURCE.html --db candidate.sqlite3 --map map.json --domain DOMAIN_ID --first --candidates 'ex:[A-Za-z]+'

1. `cut` gives one span per heading: ordinal, level, locator (heading text), anchor (HTML `id` or null), offsets and `span_sha256`. Text before the first heading is the span `(front matter)`.
2. Normalized text has one line per block element. White space runs collapse to one space. In HTML, a line break outside `<pre>` counts as a space. `span_sha256` is the SHA-256 of the UTF-8 bytes of the normalized span. A change of layout only keeps the digest.
3. A passage ID can be `psg:` plus a source key plus the section number or anchor. The `section_id` of a passage is `relational.identity('sec', edition_id, locator)` of the section that `knowledge.py build` creates.
4. `find` reads `map.json` (span anchor or locator to passage ID) and writes `{"occurrences": [...]}` for `load`, with method `pattern`. Spans without a passage are skipped. `--first` keeps the first hit of each form per span.
5. Resolution of a form with several meanings, for the passage domain D: the only meaning in D, else the only meaning in the nearest ancestor of D. When no meaning is in D or its ancestors, the meaning whose domain has the fewest edges to D in the domain tree. Two meanings in one domain or a tie leave the meaning null; `closure` lists the occurrence.
6. Pattern recognition finds only known forms. `--candidates REGEX` adds a pattern for terms without a form, such as prefixed names. Each new hit becomes an occurrence without meaning, language `zxx`. `closure` lists it as unresolved until an entity and a form exist.
7. Headings only start spans. A list item, a table row or a page of a PDF or image scan needs a manual passage with a locator and a null `span_sha256`. A scanned PDF needs text recognition (OCR) before `cut`.

## Recurring modelling patterns

1. **Built-in vocabulary terms.** A term of a standard vocabulary (for example `rdfs:domain`) cannot be an entity of the KB without punning. Record a proxy individual (`ns:rdfs-domain`) of a class such as `ns:PropertyTerm`, with `ns:definedBy` the specification and the prefixed name as a form with language `zxx`.
2. **One form, several senses.** Two definitions of the same thing from two sources are two meanings of one entity. Two different things with one written form are two entities, each with its own meaning and domain. Give each method or source family its own domain when their senses differ.
3. **Pointer entries.** A term that the sources name but that the KB does not yet define can get an entry whose definition states its kind, vocabulary and source section only. List these entries as open work.

## Competency questions

A competency-question file is SQL. Each block starts with `-- CQ: ID`. An optional `-- expect: JSON` line gives the expected rows. `cq FILE` runs each block read-only and reports `PASS` or `FAIL` for blocks with an expectation. Read views: `passage_citation`, `entity_label`, `entity_definition`, `relation`, `fact_explanation`, `fact_source_passage`, and the closure views.

## Closure check

`closure` lists five sets: occurrences whose form has no meaning, occurrences whose form has several meanings and no resolved meaning, entities without a meaning, meanings without a canonical form, and fact terms that are not entities (prefixes `rdf`, `rdfs`, `owl`, `xsd` excepted). Status `CLOSED` needs five empty sets.

## New editions

1. Record the announcement location and method in `edition_watch`.
2. Add the new edition and its sections through the statement layer. Declare `edition_successor` only with publisher support.
3. Cut the new edition into passages with the same locators and record `span_sha256` for each passage.
4. `compare-editions OLD NEW` lists added, removed and changed passages, and the meanings, forms, facts, rules and occurrences that cite a removed or changed passage. Review each affected record. Add a new version or a new record. Keep the old record with its validity dates.

## Seals and the shipped database

1. `resource_store.public_only` accepts the ontology tables. The resource-layer seal (`snapshot_export_seal`) covers the statement and resource tables only. A change to the ontology layer keeps `verify_common` valid.
2. New statement-layer records (documents, editions, sections, statements) in a sealed database need a reviewed snapshot: `resources.py build ... --source-seed`. This includes the OWL 2 RL source records. `knowledge.py build` refuses a copy of a sealed database. Until the review exists, build a separate candidate database: `knowledge.py --db candidate.sqlite3 build --seed seed.json`, then `ontology.py init`, `load-owl2rl` and `load`.
3. `seal` records the ontology digest under a review with a different author and reviewer. `verify` reports `UNSEALED`, `MATCH` or `CHANGED`.

## OWL export and consistency check

`export-owl FILE` writes Turtle to a new file: one type declaration per entity, `skos:prefLabel` and `skos:altLabel` per form with language tag, `skos:definition` per meaning, and all asserted facts (`--derived` adds the derived facts). `kb:violates` facts are not exported. `check-owl FILE` runs the OWL 2 RL closure of `owlrl` and reports `consistent` and the inconsistency messages. Install the dependency from `kb/requirements-reasoning.txt`.
