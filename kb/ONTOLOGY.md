# Ontology layer of the SQLite knowledge base

The ontology layer extends the statement layer (`schema.sql`). Schema: `ontology.sql`. Code: `ontology.py` (records, queries, export), `reasoning.py` (forward-chaining engine), `owl2rl.py` (OWL 2 RL rules). Commands run from the package root. All commands except `check-owl` use the Python standard library only.

## Records

1. **Source passage** (`source_passage`). A cited part of one `document_section`. Stable ID. Fields: section, optional statement, ordinal, locator, own-word `summary`, optional `span_sha256` (SHA-256 of the source span, for edition comparison). A passage holds no verbatim source text.
2. **Domain** (`domain`). A field of use of a meaning. Tree through `parent_domain_id`. Domain `general` always exists. A domain can link to a `subject` of the statement layer.
3. **Entity** (`entity`). The thing that a meaning designates. Kinds: `class`, `individual`, `object_property`, `datatype_property`, `annotation_property`, `datatype`, `concept`. Status `active` or `deprecated`, with `replaced_by` and validity dates.
4. **Meaning** (`meaning`). One sense of an entity in one domain, with one definition. `definition_kind` is `textual` or `logical`. `authority` gives the source order: `domain_passage`, `domain_reference`, `general_reference`. A meaning cites a passage, or a general reference with title, URI, edition and locator. `definition_status` is `defined` (own-word definition) or `pointer` (the entry gives kind, vocabulary and source section only). A meaning is current when today is inside its validity dates (view `current_meaning`). The label, definition, closure views and `passages.py find` use current meanings only.
5. **Lexical form** (`lexical_form`, `meaning_form`). A written form with its language and normalized form. `meaning_form` attaches a form to a meaning with a type: `canonical`, `synonym`, `abbreviation`, `acronym`, `inflection`, `variant`, `misspelling`. One form can attach to several meanings in several domains.
6. **Occurrence** (`entity_occurrence`). One result of named entity recognition: a form found in a passage, with offsets and method (`parser`, `pattern`, `statistical`, `language_model`, `manual`). `meaning_id` stays null until the meaning is resolved. `load` sets it later (see "Loading records").
7. **Form decision** (`form_decision`). A recognition candidate that is no term of the KB: decision `not_a_term` or `out_of_scope`, with a reason. Its occurrences leave the closure check.
8. **Fact** (`fact`). One triple: subject, predicate, object, `object_kind` (`entity` or `literal`), datatype, language. An asserted fact cites a passage. A derived fact names its reasoning run. Fact ID: `fact-` and 24 hex digits of the SHA-256 of subject, predicate, object and object kind; datatype and language enter the hash only when one of them is set. Unique key: subject, predicate, object, object kind, datatype, language. Terms are prefixed names (`prefix:local`); `namespace` maps prefixes to IRIs.
9. **Rule** (`inference_rule`, `rule_exception`). Fields: kind (`owl2rl`, `kb`, `case`), stratum, priority, condition and action in own words, head predicate, body pattern, body SQL, source passage, status, validity dates. `case` rules are the Boolean rules of `rule_version`; `knowledge.py infer` executes them. `rule_exception` declares each predicate that a rule negates, with a description and an optional passage.
10. **Trace** (`fact_trace`, `fact_premise`). For each derived fact: rule ID and version, run, round, and the ordered premise fact IDs.
11. **Edition watch** (`edition_watch`). For each document: where and how the publisher announces a new edition, last check date, last seen edition.
12. **Release** (`ontology_release`). SHA-256 over all rows of the ontology tables, with author and reviewer. Author and reviewer must differ. `form_decision`, `term_candidate`, `excluded_form` and `record_withdrawal` enter the digest only when they hold rows, so the digest of an earlier release stays valid.
13. **Term candidate** (`term_candidate`). One candidate term of a recognition run (`passages.py terms --document`) for one document: normalized text, language, method, number of occurrences, optional passage, optional noise class (`url`, `identifier_part`). A later run replaces the row of the same document, text and language. `closure` lists each candidate whose normalized text has no meaning and no form decision.
14. **Excluded form** (`excluded_form`). A candidate string that must not enter the KB: protected content, or an example outside the scope of the KB. Decision `protected` or `out_of_scope`, with a reason. The table stores the SHA-256 of the normalized string (`ontology.py term-digest TEXT`), not the string. `load` drops candidates with that digest; `passages.py terms` and `find` skip it.
15. **Withdrawal** (`record_withdrawal`). One row removed by `withdraw`: table, the removed row as JSON, reason and date. A protected string is kept as `sha256:` and its digest.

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

A migrated passage `psg:STATEMENT_ID` has the section locator and a null `span_sha256`. Set the digest with `load` (a passage record with the same fields and `span_sha256`).

## Upgrade of an existing layer

Every write command (`init`, `load`, `load-owl2rl`, `reason`, `seal`) upgrades an earlier layer first. Each step runs once:

1. Adds `meaning.definition_status` with the value `defined` for every existing meaning. `load` cannot change this value. A reviewed SQL `UPDATE` sets `pointer` on the existing pointer entries.
2. Rebuilds `fact` with the unique key that includes datatype and language, and recomputes the ID of each fact with a datatype or a language in `fact`, `fact_trace` and `fact_premise`.
3. Creates every view of `ontology.sql` again, and the tables added later (`term_candidate`, `excluded_form`, `record_withdrawal`).

Read commands on a layer before the upgrade create the missing views as temporary views. A check that needs a missing column reports count 0 with a note.

## Rules and reasoning

1. A rule body is one read-only SELECT over the view `active_fact`. It returns `subject`, `predicate`, `object`, `object_kind` and `premises` (JSON array of fact IDs), optionally followed by `datatype` and `language`. SQL function `fact_id(s, p, o, kind[, datatype, language])` gives the ID of a fact of the same batch. The authorizer refuses a write and a direct read of `fact`, `fact_trace` or `fact_premise`: a body reads facts through `active_fact` only, so validity dates apply.
2. A pattern rule gives `body` (triple patterns, `?x` is a variable), `head`, optional `negated` groups and `filters` (`=`, `<>`). `reasoning.compile_pattern` writes the SQL. A variable in a subject or predicate position binds only to entity objects.
3. `reason --as-of DATE` deletes all derived facts and recomputes them. Facts and rules outside their validity dates at DATE are inactive. Strata run in ascending order. In stratum S, the rules of all strata up to S run in stratum and priority order until no rule adds a fact (fixed point). The facts of a higher stratum are closed under the rules of the lower strata. The first rule that derives a fact gives its trace.
4. An asserted fact outside its validity dates does not block a derivation of the same triple at DATE. The existing row gets a trace and is active through it; its origin stays `asserted`. `reasoning_run.derived` counts all traces of the run.
5. A rule with a head predicate must derive that predicate only. Another predicate stops the run.
6. Exceptions use stratified negation. Each negated predicate must be declared in `rule_exception`. A body with `NOT EXISTS`, `NOT IN` or `EXCEPT` and no declared exception is refused at `load` and at `reason`; each declared predicate must occur as a quoted literal in the body. A rule may negate a predicate only when every rule that can produce it (any rule with a null head predicate included) is in a lower stratum. Put curated rules with exceptions in stratum 1 or higher. After the fixed point, each rule with an exception runs again: a fact that it derived and no longer derives stops the run (a lower rule produced the negated predicate from a fact of a higher stratum).
7. A rule that detects an inconsistency derives `(x, kb:violates, RULE_ID)` with a literal object. `reasoning_run.inconsistencies` counts them.
8. `explain FACT_ID` returns the derivation tree down to asserted facts, with the rule of each step and all source passages. View `fact_source_passage` gives the same passages. An asserted fact that is a premise cannot be deleted while derived facts exist.
9. Rule versions. `reason` runs the highest version of each rule that is active at DATE. A new version with `valid_from` closes each earlier open version of the same rule (`valid_until` = that date). Without `valid_from`, `structure` lists the earlier versions without an end date (`superseded_rule_open`); set their `valid_until` with `load`.
10. Rule filter lint. `structure` lists KB pattern rules that match the reflexive and bottom facts of OWL 2 RL (`rule_filter_warning`): a cycle check (`?a P ?b` and `?b P ?a` with P subclass, subproperty, equivalence or sameAs) without the filter `?a <> ?b`, and a body with `owl:disjointWith` and a variable subject of `rdfs:subClassOf` without the filter `?c <> owl:Nothing`.

## OWL 2 RL coverage

Source: OWL 2 Web Ontology Language Profiles (Second Edition), W3C Recommendation 2012-12-11, https://www.w3.org/TR/owl2-profiles/, section 4.3, tables 4 to 9. Loading needs the statement records of `owl2rl.source_seed()` (IDs `W3C-OWL2-RL-T4` to `W3C-OWL2-RL-T9`). `owl2rl-seed` prints them as a seed for `knowledge.py build --seed` or `resources.py build --source-seed`. `load-owl2rl` loads the rules after the statement records exist. A rule whose condition, action, head predicate or SQL changed gets the next version; the earlier version stays.

1. Implemented (76 rule records): eq-sym, eq-trans, eq-rep-s, eq-rep-p, eq-rep-o, eq-diff1, eq-diff2, eq-diff3; prp-dom, prp-rng, prp-fp, prp-ifp, prp-irp, prp-symp, prp-asyp, prp-trp, prp-spo1, prp-spo2, prp-eqp1, prp-eqp2, prp-pdw, prp-adp, prp-inv1, prp-inv2, prp-key, prp-npa1, prp-npa2; cls-nothing2, cls-int1, cls-int2, cls-uni, cls-com, cls-svf1, cls-svf2, cls-avf, cls-hv1, cls-hv2, cls-maxc1, cls-maxc2, cls-maxqc1 to cls-maxqc4, cls-oo; cax-sco, cax-eqc1, cax-eqc2, cax-dw, cax-adc; scm-cls (four rules), scm-sco, scm-eqc1 (two rules), scm-eqc2, scm-op (two rules), scm-dp (two rules), scm-spo, scm-eqp1 (two rules), scm-eqp2, scm-dom1, scm-dom2, scm-rng1, scm-rng2, scm-hv, scm-svf1, scm-svf2, scm-avf1, scm-avf2, scm-int, scm-uni.
2. `prp-trp`, `scm-sco` and `scm-spo` use a recursive CTE. The list rules walk `rdf:first` and `rdf:rest` with a recursive CTE and cite every list fact as a premise. `prp-spo2` follows the chain with a recursive CTE.
3. `scm-cls` derives `c rdfs:subClassOf c` and `c rdfs:subClassOf owl:Thing` for each class. A KB rule that detects a subclass cycle must filter `?a <> ?b`. A query for superclasses must leave out the class itself and `owl:Thing`, or read asserted facts only.
4. `structure` lists the rules of `owl2rl.py` that the database lacks or holds in an earlier form (`owl2rl_stale`). After a code update, run `load-owl2rl --valid-from DATE`, then `reason`.
5. Not implemented: eq-ref (one `owl:sameAs` fact per term; the store compares terms by identity); cls-thing, cls-nothing1 and prp-ap (axiomatic triples without premises); dt-type1, dt-type2, dt-eq and dt-diff (they need the value spaces of the datatypes). `owlrl` computes these; its closure is a superset of the SQL closure.

## Commands

    python -B kb/ontology.py owl2rl-seed > owl2rl-seed.json
    python -B kb/knowledge.py --db candidate.sqlite3 build --seed seed.json
    python -B kb/ontology.py --db candidate.sqlite3 init
    python -B kb/ontology.py --db candidate.sqlite3 load records.json
    python -B kb/ontology.py --db candidate.sqlite3 load-owl2rl
    python -B kb/ontology.py --db candidate.sqlite3 reason --as-of 2026-12-07
    python -B kb/ontology.py explain FACT_ID
    python -B kb/ontology.py query "SELECT label,domain_id FROM entity_label WHERE label='class'"
    python -B kb/ontology.py cq questions.sql
    python -B kb/ontology.py closure
    python -B kb/ontology.py coverage
    python -B kb/ontology.py structure --declaration ex:declaredIn
    python -B kb/ontology.py --db candidate.sqlite3 withdraw withdrawal.json
    python -B kb/ontology.py term-digest 'TEXT'
    python -B kb/ontology.py compare-editions OLD_EDITION_ID NEW_EDITION_ID
    python -B kb/ontology.py export-owl ontology.ttl
    python -B kb/ontology.py check-owl ontology.ttl
    python -B kb/ontology.py --db candidate.sqlite3 seal RELEASE_ID review.json
    python -B kb/ontology.py verify

Every command reads `kb/engineering.sqlite3` unless `--db` names another file.

## Loading records

`load` reads one JSON object with the optional lists `passages`, `domains`, `entities`, `meanings`, `forms`, `occurrences`, `facts`, `rules`, `decisions`, `edition_watch`, `exclusions`, `candidates` and the object `namespaces`. The field names are the column names of `ontology.sql`. A form, occurrence or decision gives `written_form` and `language`; a fact gives `triple`. An exclusion gives `term_sha256` (or `written_form`, which is not stored), `decision` and `reason`. A candidate gives `document_id`, `term`, `language`, `method`, `count`, optional `passage_id` and `noise`: the output of `passages.py terms --document`. An identical row is skipped. A changed row with an existing key fails, with these exceptions: a null `summary` or `span_sha256` of a passage, a null `meaning_id` of an occurrence, and a null `valid_until` of a meaning, entity, fact or rule can be set; an entity can get `replaced_by` and the status `deprecated`. A value that is already set cannot change; add a new record.

## Record maintenance

1. **Pointer entry to defined meaning.** Add a new meaning (new ID, `definition_status` `defined`, own-word definition, citation) and its forms. Set `valid_until` of the pointer meaning in its record and load the file again. The pointer meaning stays as history; the closure views read current meanings only. A change of `definition_status` in place fails.
2. **Changed meaning, fact or rule.** Add a new record (a new meaning ID, a new fact, or a new rule version). Close the old record with `valid_until`.
3. **Removal before a release.** `withdraw FILE` removes form attachments (with the occurrences resolved through them), occurrences, form decisions and candidates. The JSON gives `reason` and the lists `forms`, `occurrences`, `decisions`, `candidates` (fields in `ontology.py withdraw`). A lexical form without any remaining use is removed. Each removed row goes to `record_withdrawal`. Meanings, entities, facts and rules are never removed; close them with `valid_until`. After a seal, a withdrawal makes `verify` report `CHANGED`.
4. **Protected string.** `withdraw` with `"protected": true` (and `"all_occurrences": true`) for each form of the string, then `load` an exclusion with its digest. Record files that are committed hold the digest only.

## Passages and named entity recognition

`kb/passages.py` cuts a source representation into spans, lists candidate terms and finds lexical forms in the spans. It outputs offsets, locators, digests and candidate terms. It outputs no source prose.

    python -B kb/passages.py terms SOURCE.html --db candidate.sqlite3 > terms.json
    python -B kb/passages.py cut SOURCE.owl
    python -B kb/passages.py cut SOURCE.html
    python -B kb/passages.py cut SOURCE.txt --format text --heading '^(\d+(\.\d+)*)\s'
    python -B kb/passages.py find SOURCE.html --db candidate.sqlite3 --map map.json --domain DOMAIN_ID --first --candidates 'ex:[A-Za-z]+' --terms terms.json
    python -B kb/passages.py overlap SOURCE.html --db candidate.sqlite3 --map map.json

1. `cut` gives one span per heading: ordinal, level, locator (heading text), anchor (HTML `id` or null), key, offsets and `span_sha256`. Text before the first heading is the span `(front matter)`.
2. Normalized text has one line per block element. White space runs collapse to one space. In HTML, a line break outside `<pre>` counts as a space. `span_sha256` is the SHA-256 of the UTF-8 bytes of the normalized span. A change of layout only keeps the digest.
3. A passage ID can be `psg:` plus a source key plus the section number or anchor. The `section_id` of a passage is `relational.identity('sec', edition_id, locator)` of the section that `knowledge.py build` creates.
4. `find` reads `map.json` (span key, anchor or locator to passage ID) and writes `{"occurrences": [...]}` for `load`, with method `pattern`. Spans without a passage are skipped. `--first` keeps the first hit of each form per span. The key of a span is its anchor, else its locator; the n-th span (n > 1) with the same locator and no anchor has the key `LOCATOR #n` (same rule as `compare-editions`). `map FILE --prefix PREFIX` writes a map skeleton with every key. `--stop-forms FILE` (JSON list) leaves common words that are also forms unmatched in this source. `--resolve FILE` (JSON object from written form to meaning ID) resolves a form for this source.
5. Resolution of a form with several meanings, for the passage domain D: the only meaning in D, else the only meaning in the nearest ancestor of D. When no meaning is in D or its ancestors, the meaning whose domain has the fewest edges to D in the domain tree. Two meanings in one domain or a tie leave the meaning null; `closure` lists the occurrence.
6. Pattern recognition finds only known forms. `--candidates REGEX` adds a pattern for terms without a form, such as prefixed names. Each new hit becomes an occurrence without meaning, language `zxx`. `closure` lists it as unresolved until an entity and a form exist, or a form decision exists.
7. `terms` lists candidate terms that have no form yet and no excluded digest. Method `parser`: HTML `<dfn>`, `<dt>` and `<abbr title>`, RDF/XML `rdfs:label`, `skos:prefLabel` and `skos:altLabel`. Method `statistical`: word sequences of 1 to 4 words (one word only with a hyphen) with at least `--min-count` occurrences (default 3) and no stop word at either end. `find --terms` turns each hit of a candidate term into an occurrence without meaning, with the method and language of the term. Each term gives `spans` (number of spans that hold it), the span of its definition markup (parser) or of its most frequent span (statistical) as `ordinal`, `locator`, `anchor` and `key`, and `noise`: `url` (a word is a URL part such as `http`, `www`, `org`) or `identifier_part` (most occurrences are part of a prefixed name, URL or path). The order puts noise last, then parser terms, then by `spans` and `count`. `--document DOC [--map MAP]` writes `{"candidates": [...]}` for `load`. Review each candidate: create the entity, meaning and form, or record a form decision (`not_a_term`, `out_of_scope`) with a reason, or an exclusion.
8. Format `rdf` (`.owl`, `.rdf`, RDF/XML): one span per top-level resource with `rdf:about`. The locator is the IRI; the anchor is the local name. The span text is the literal values of the resource.
9. `overlap SOURCE --db DB --map MAP` compares each record that cites a mapped passage (meaning definition, passage summary, rule condition and action, exception description) with the span, and lists the records that share a run of at least `--min-words` words (default 6). Before the comparison, the heading line of the span and each lexical form of at least `--mask-words` words (default 3) are masked in the record. Rewrite each listed record in own words. The output holds record IDs and run lengths only.
10. Headings only start spans. A list item, a table row or a page of a PDF or image scan needs a manual passage with a locator and a null `span_sha256`. A PDF needs text extraction with a declared external tool (for example `pdftotext` of Poppler); a scanned PDF needs text recognition (for example `tesseract`). Write the text to a local file outside the repository, then run `cut --format text`, `terms` and `find` on it.
11. `support SOURCE --db DB --map MAP` lists each current meaning whose cited span holds fewer than `--min-words` words after its heading line (default 25), or holds none of the forms of the meaning. A listed meaning cites a title, a heading or a navigation block, or the wrong span.
12. `inspect FILE` reports the quality of a text extraction: span count, duplicate locators, numbered headings out of order, share of lines of 1 or 2 characters, share of characters outside letters, digits, white space and common punctuation, and lines that end with a hyphen.

## Recurring modelling patterns

1. **Built-in vocabulary terms.** A term of a standard vocabulary (for example `rdfs:domain`) cannot be an entity of the KB without punning. Record a proxy individual (`ns:rdfs-domain`) of a class such as `ns:PropertyTerm`, with `ns:definedBy` the specification and the prefixed name as a form with language `zxx` (no linguistic content, ISO 639-2).
2. **One form, several senses.** An entity is one thing. A meaning is one definition of that thing in one domain. Two definitions of the same thing (same genus, same instances) from two sources are two meanings of one entity. Two definitions with a different genus or different instances describe two things: record two entities, each with its own meaning, domain and form attachment. OOPS! pitfall P01 (polysemous elements) is one entity for two things. Give each method or source family its own domain when their senses differ, and put each meaning in the domain of its source family.
3. **Pointer entries.** A term that the sources name but that the KB does not yet define can get a meaning with `definition_status` `pointer`: its definition states kind, vocabulary and source section only. `closure` lists current pointer entries; the status stays `OPEN` until each has an own-word definition. Replace a pointer entry by a new meaning (see "Record maintenance").
4. **Top classes.** A class without a superclass in the KB declares one with an asserted `rdfs:subClassOf` fact that cites a passage: an upper-level class, or `owl:Thing` for an intended top class. `structure` lists the classes without one.
5. **Domains and ranges.** Take `rdfs:domain` and `rdfs:range` from the source declaration. Without one, use the most specific class that holds every intended subject or object according to the source text, and the lowest common superclass for a union. Do not derive them from the facts that use the property: OWL 2 RL rules prp-dom and prp-rng type every later subject and object, and a wrong domain gives disjointness violations. A datatype property has a datatype as its range.
6. **Declaration facts.** A fact that names the ontology or document that declares an entity gives no domain relation. Use `rdfs:isDefinedBy`, an annotation property, or a property with `rdfs:subPropertyOf rdfs:isDefinedBy`; `structure` does not count these facts as relations.

## Competency questions

A competency-question file is SQL. Each block starts with `-- CQ: ID`. An optional `-- expect: JSON` line gives the expected rows. An optional `-- terms: JSON` line lists the terms of the question (labels or IDs) that the SQL may quote. `cq FILE` runs each block read-only and reports `PASS`, `FAIL` or `LOOKUP` for blocks with an expectation. `LOOKUP`: the rows equal the expectation, but the SQL quotes an expected identifier, a lexical form of an expected identifier, or a LIKE pattern that matches one of them, and that quote is no declared question term; the query proves that the record exists, not that the KB finds the answer. Read views: `passage_citation`, `entity_label`, `entity_definition`, `relation`, `fact_explanation`, `fact_source_passage`, and the check views.

1. Start a query from the terms of the question (labels through `entity_label`, or a class or property named in the question), never from the answer IDs.
2. Return the answer content: definitions, related entities, rule conditions, source locators.
3. A question above the lookup level uses a join over `relation` or `fact`, a recursive closure, a derived fact (`origin='derived'`) or a rule.

## Closure check

`closure` lists seven sets: occurrences whose form has no meaning and no form decision, candidate terms without meaning and without form decision (`untriaged_candidate`), occurrences whose form has several meanings and no resolved meaning, entities without a current meaning, current pointer entries, current meanings without a canonical form, and fact terms that are not entities (prefixes `rdf`, `rdfs`, `owl`, `xsd`, `kb` excepted). Status `CLOSED` needs seven empty sets.

`closure` sees only recognized occurrences. A source without a recognition run adds nothing to it. Two further checks measure what the closure check cannot see:

1. `coverage` lists documents with passages and no occurrence, documents with passages and no candidate run (`document_without_term_run`), and cited passages without an own-word summary. Status `COVERED` or `PARTIAL`.
2. `structure` lists classes without an asserted superclass, entities without an asserted fact other than a declaration (view `declaration_predicate`: `rdf:type`, `rdfs:isDefinedBy`, annotation properties, sub-properties of `rdfs:isDefinedBy`; `--declaration P` adds a predicate), object and datatype properties without `rdfs:domain` or `rdfs:range`, canonical forms shared by two entities in one domain (`shared_canonical_label`), earlier rule versions without an end date, rule filter warnings, stale OWL 2 RL rules and the active `kb:violates` facts. Status `COMPLETE` or `INCOMPLETE`.

## New editions

1. Record the announcement location and method in `edition_watch`.
2. Add the new edition and its sections through the statement layer. Declare `edition_successor` only with publisher support.
3. Cut the new edition into passages with the same locators and record `span_sha256` for each passage.
4. `compare-editions OLD NEW` keys passages by locator; the n-th passage with the same locator (by ordinal) has the key `LOCATOR #n`. It lists added, removed and changed passages, passages with a digest on one side only or on no side (`no_digest`), and the meanings, forms, facts, rules and occurrences that cite a removed or changed passage. Review each affected record and each `no_digest` passage. Add a new version or a new record. Keep the old record with its validity dates.

## Seals and the shipped database

1. `resource_store.public_only` accepts the ontology tables. The resource-layer seal (`snapshot_export_seal`) covers the statement and resource tables only. A change to the ontology layer keeps `verify_common` valid.
2. New statement-layer records (documents, editions, sections, statements) in a sealed database need a reviewed snapshot: `resources.py build ... --source-seed`. This includes the OWL 2 RL source records. `knowledge.py build` refuses a copy of a sealed database. Until the review exists, build a separate candidate database: `knowledge.py --db candidate.sqlite3 build --seed seed.json`, then `ontology.py init`, `load-owl2rl` and `load`.
3. `resources.py build` refuses an empty resource set. A source set without a resource enters the shipped database with at least one resource that cites it, for example the procedure resource that the sources support. The author decides the merge of a candidate database into the shipped database.
4. `seal` records the ontology digest under a review with a different author and reviewer. `verify` reports `UNSEALED`, `MATCH` or `CHANGED`.

## OWL export and consistency check

`export-owl FILE` writes Turtle to a new file. An entity with an IRI appears under that IRI in every triple. Per entity: one type declaration; per language one `skos:prefLabel` (the canonical form of the first meaning by meaning ID), the other forms as `skos:altLabel`, misspellings as `skos:hiddenLabel`, and no form under two label properties (SKOS Reference, sections 5.4 and 5.5). An entity with one meaning gets `skos:definition`. An entity with several meanings gets one `kb:hasMeaning` node per meaning with `skos:definition` and `kb:inDomain`. All asserted facts follow; `--derived` adds the derived facts. `kb:violates` facts are not exported. `check-owl FILE` runs the OWL 2 RL closure of `owlrl` and reports `consistent` and the inconsistency messages. Install the dependency first: `python3 -m pip install -r kb/requirements-reasoning.txt`.
