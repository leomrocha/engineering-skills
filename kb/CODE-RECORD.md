# Knowledge base code record

Record of the `kb/` code and the `installers/` folder at branch `improve/ontology-creation`, base commit `41bc16e`. Each entry names the purpose, the tables, the functions and the commands. One uv environment runs the code: `uv sync` once, then `uv run` for each script and test; no other install step exists. `pyproject.toml` declares `docling` (`kb/extract.py`, `kb/passages.py` format `docling`), `rdflib` (`kb/rdfimport.py`, `kb/extract.py`), `pypdfium2` (the PDF page sizes, document information, outline and failed page text in `kb/extract.py`) and `owlrl` (`check-owl`). The other Python code uses the standard library only. SQLite FTS5 is required for the ranked search indexes.

## Database layers

1. **Statement layer.** Schema `kb/schema.sql`, `PRAGMA user_version=4`. `kb/ontology.py` sets `PRAGMA user_version=5` on a database with the current ontology layer. Writer `kb/relational.py`. Publisher documents, editions, sections, statements, aliases, subjects and versioned rules.
2. **Resource layer.** Schema `kb/resources.sql`. Writer `kb/resource_store.py`. Reviewed resource revisions (protocols, checklists, tools, materials, components, tolerances and others), steps, comparisons, links, rule pins and sealed snapshots.
3. **Source representation layer.** Schema `kb/source_representation.sql`. One row per acquired representation of an edition (URL, SHA-256, bytes, type, date).
4. **Project run layer.** Schema `kb/project.sql`. Only in a new project-local file written by `knowledge.py infer --project-run`.
5. **Private English layer.** Schema `kb/controlled_language.sql`. Only in private project snapshots written by `kb/controlled_language.py`.
6. **Ontology layer.** Schema `kb/ontology.sql`. Writer `kb/ontology.py`. Engine `kb/reasoning.py`, rules `kb/owl2rl.py`. Passages, domains, entities, meanings, lexical forms, occurrences, facts, rules, derived facts with traces, edition watch and release seals. Added on branch `improve/ontology-creation`. Operator documentation: `kb/ONTOLOGY.md`.

Row times: each table of layers 1, 2, 3, 4 and 6 and of the private file of `kb/resource_private.py` has the columns `_created_at` (UTC time of the insert of the row) and `_last_updated_at` (UTC time of the last write of the row). The function `write` of `kb/row_write.py` sets both columns, and each tool writes rows through `write`. No trigger sets them. A row of a database of before the row time columns holds null in both columns. The digests `distribution_digest` and `rows_digest` and the exchange records of `kb/catalog.py` leave out the row time columns. Layer 5 holds no row time columns: the SHA-256 checksum of the snapshot file is the name of the snapshot.

The shipped database `kb/engineering/engineering.sqlite3` holds layers 1 to 3 and the FTS5 indexes `statement_fts` and `resource_fts`. Observed row counts at the base commit: 80 `source_document`, 83 `document_edition`, 2,609 `document_section`, 2,702 `source_statement`, 44 `rule_version`, 83 `rule_premise`, 658 `term_alias`, 24 `subject`, 2,827 `resource_revision`, 157 `resource_snapshot`.

## kb/schema.sql

Statement layer DDL. All statements use `CREATE ... IF NOT EXISTS`.

| Object | Kind | Content |
|---|---|---|
| `source_document` | table | `document_id` PK, `issuer`, `title` |
| `document_edition` | table | `edition_id` PK, `document_id` FK, `revision`, `publication_type`, `url` |
| `document_section` | table | `section_id` PK, `edition_id` FK, `locator` |
| `source_statement` | table | `statement_id` PK, `section_id` FK, `statement_kind` in (`requirement`, `recommendation`, `definition`, `reported_result`, `scope_description`), `statement_text`, `scope`, `limits`, `status`, `acquisition`, `procedure_choice` |
| `requirement`, `recommendation`, `term_definition`, `reported_result` | views | `source_statement` filtered by `statement_kind` |
| `acquisition_receipt` | table | one receipt per edition: `url`, `sha256`, `bytes`, `content_type`, `retrieved` |
| `statement_relationship` | table | `subject_id`, `predicate`, `object_id` (statements), `scope`. `relational.build` writes `related_primary` and `supersedes`. The shipped database has 9 predicates, 44 rows; 32 rows are `supersedes` |
| `term_alias` | table | `label`, `language`, `statement_id`, `source_section_id` |
| `rule_version` | table | `rule_id`, `version` PK, `scope`, `conclusion_predicate`, `cited_statement_id` |
| `rule_premise` | table | `rule_id`, `version`, `position` PK, `predicate` |
| `citation_path` | view | document, edition, section, statement and citing rule in one row |
| `subject` | table | `subject_id` PK, `name`, `parent_subject_id` (tree) |
| `subject_alias` | table | subject labels by language with source section |
| `statement_subject` | table | statement to subject |
| `edition_timing` | table | `publication_date`, `applicable_from`, `applicable_until` per edition |
| `edition_successor` | table | `previous_edition_id` to `next_edition_id` |
| `rule_review` | view | rule versions whose cited edition has a successor |
| `statement_discipline` | table | statement to discipline label |

A rule is a conjunction of premise predicates that concludes one predicate. Premises and conclusions are predicate names, not statement IDs. The rule cites one statement.

## kb/relational.py

SQLite adapter of the statement layer. Rule execution stays in `knowledge.py`.

| Function | Action |
|---|---|
| `identity(prefix, *parts)` | Stable ID: prefix and the first 24 hex digits of the SHA-256 of the JSON parts. |
| `insert(db, table, values)` | Inserts a row. An identical row is skipped. A different row with the same key fails on the key. |
| `rebuild_index(db)` | Rebuilds the FTS5 table `statement_fts` from `citation_path`. |
| `build(db, seed)` | Runs `schema.sql`, imports `evidence`, relations, subject tables, `aliases` and `rules` from a seed JSON object. Refuses a version 0.3 database and a rule cited on an `enrichment` or `public-scope-only` edition. Returns `{"inserted": N}`. |
| `records(db, table)` | Reads rules (`table='rule'`) or evidence records back as seed-shaped dictionaries. |
| `migrate(db, source)` | Reads the 0.3 tables `evidence` and `rule` from an old file and builds them into the new file. |
| `save_run(project, source, result)` | Creates a new project file, copies the public database into it, adds `project.sql` and stores the case, observations, conclusions and premise states. |

## kb/knowledge.py

CLI over the statement layer: offline search, append-only import and deterministic rule replay. Every command needs `--db FILE`; the option has no default.

| Command | Action |
|---|---|
| `build [--seed FILE]` | `relational.build` into `--db`. Refused on a database that holds a resource snapshot. |
| `migrate-03 OLD` | `relational.migrate` into a new `--db`. |
| `search TERM` | Exact ID match first, then alias match, then substring match over the JSON of each record. |
| `navigate ID` | `citation_path` rows for a document, edition, section, statement or rule ID. |
| `infer CASE [--project-run FILE]` | Rule replay. Prints the proof and the database SHA-256. Optional project run file. |

`infer(db, case, pinned_only=False)` is the inference engine. Input: `facts` (lists of Boolean observations per predicate), `scopes` (applicability per scope: `applicable`, `not_applicable`, `unknown`, `conflict`) and optional `rule_versions`. It orders the rules so that a rule runs after the producers of its inputs, and it refuses a cycle. Each rule result is one of `PASS`, `FAIL`, `UNKNOWN`, `CONFLICT`, `NOT_APPLICABLE`. Missing observations give `UNKNOWN`. Contrary observations give `CONFLICT`. A withdrawn or inactive cited statement gives `UNKNOWN`. Each proof step holds the rule, the applicability, the premise states, the result and the citation. The decision field is always `OPEN`. One rule has a hard-coded scope exception (`national_oversight` with subject `aircraft_design`).

Every command checks `resource_store.public_only`. A database with a resource snapshot is also checked by `verify_common`.

## kb/resource_rules.py

Dependency resolution and replay of rule-backed resources.

| Function | Action |
|---|---|
| `contract(db, resource)` | Recursive CTE over `resource_link` with relation `depends_on`, joined to `resource_rule` and `rule_version`. Returns the pinned rules with inputs and citations, and the primitive inputs. Refuses two rules with one output and a derived predicate without a pinned producer. |
| `replay(db, resource, args)` | Maps the caller scope to applicability, keeps only primitive facts, refuses supplied derived facts, calls `knowledge.infer(..., pinned_only=True)`, adds the resource pin and section, edition and document IDs to each step. Returns the final step, the derivation and the primitive observations. |

## kb/resource_model.py

Typed comparisons and calculations without SQLite.

| Name | Content |
|---|---|
| `KINDS` | Resource kinds: concept, definition, requirement, recommendation, assumption, equation, reported_result, worked_example, reasoning_check, protocol, process, checklist, tool, material, component, tolerance, reference. |
| `OUTCOMES`, `BRANCHES` | The five outcomes and the default next action for each. |
| `valid`, `observed` | Type and unit checks of one observation field. Several distinct values give `CONFLICT`. A missing value or unit gives `UNKNOWN`. |
| `compare(check, facts)` | Operators `eq`, `eq_field`, `ge`, `le`, `present`, `yyyymmdd`, `abs_diff_le`. |
| `calculate(spec, facts)` | Operations `reciprocal`, `availability_ratio`, `cyclomatic_single_graph`, `sum`, `product`. A non-finite result gives `UNKNOWN`. |
| `evaluate(resource, case, rule_proof)` | Gates the calculation on the other checks and the rule proof, runs the checks, combines outcomes in the order `CONFLICT`, `FAIL`, `UNKNOWN`, `NOT_APPLICABLE`, `PASS`, maps steps to outcomes and returns the next step and next action. |

## kb/resource_store.py

Writer and reader of the resource layer.

| Function | Action |
|---|---|
| `TABLES`, `BASE_TABLES` | Resource-layer and statement-layer table lists. |
| `public_only(db)` | Refuses a database with any table outside the two lists and the FTS5 tables. |
| `distribution_digest(db)`, `verify_common(db)` | Canonical digest over all rows. The digest must match a `snapshot_export_seal`. Foreign keys must hold. |
| `add_resource(db, r, review)` | Validates and inserts one resource JSON object with dates, steps, checklist, comparisons, branches, details, links, rule pin and calculation. |
| `import_reviewed(db, data, review, base_hash)` | Imports JSON Lines resources under a review receipt, creates a snapshot with its members and seal. |
| `get(db, id, rev, snapshot)` | Reads one resource revision with citation, dates, steps, checks, checklist, branches, details, links, rule and source representation. |
| `discover(db, args)` | Keyword (BM25), phrase or exact search with filters. |
| `rebuild_resource_index(db)`, `applicability_dates` | FTS5 index of resources and date applicability. |

## kb/resources.sql

Resource layer DDL: `resource_revision`, `resource_dates`, `publication_dates`, `protocol_step`, `resource_checklist`, `checklist_item`, `reasoning_comparison`, `protocol_branch`, `resource_detail`, `resource_link`, `resource_rule`, `resource_snapshot`, `snapshot_member`, `resource_calculation`, `calculation_input`, `snapshot_export_seal`, `step_comparison`, and the views `material_specification`, `component_specification`, `tool_specification`, `tolerance_specification`.

## kb/resources.py

CLI and read interface of the resource layer. Commands: `build DEST INPUT REVIEW [--source-seed SEED]`, `markdown DIR`, `private-init`, `private-add`, `private-list`, `private-impact` (file argument, JSON on stdin), `discover`, `get`, `evaluate`, `select`, `source` (JSON on stdin) and `mcp`. `decision()` combines `resource_rules.replay` and `resource_model.evaluate` with date applicability.

## Other kb files

| File | Action |
|---|---|
| `kb/acquire.py` | `DOWNLOAD_URL --path FILE --source-list FILE --id ID [--title] [--publisher] [--edition] [--url] [--licence]`. Downloads one HTTPS URL on the same host to `--path` only when no file exists there; limits the size to 64 MiB; never replaces a file. Then adds or updates one entry of the JSON Lines source list of `--source-list`: `id`, `path`, `title`, `publisher`, `edition`, `url`, `download_url`, `licence`, `sha256`. No side file per source. Functions `read_source_list`, `entry_path`, `upsert_entry`, `fetch`. |
| `kb/extract.py` | Commands `extract --source-list FILE --out DIR` (reads the file of each entry; never downloads; Docling converts `.html`, `.htm` and `.md` to `OUT/docling/ID.json`; writes the metadata of each `.pdf` (size in bytes, page count, page sizes, outline, document information keys of `pypdfium2`) into the manifest key `pdf`; lists `.ttl`, `.owl` and `.rdf` with class `structured` and other suffixes with class `unsupported`; writes `OUT/manifest.json`) and `plan --out DIR --short-pdf-pages N` (writes `OUT/pdf/ID/plan.json` with the sequences of each PDF). Functions for `kb/build.py`: `next_windows` (the open window of each sequence), `open_windows` (cuts the window file of each open window into `OUT/pdf/ID/windows/` with `pypdfium2` `import_pages` and compares each page with `docling-parse`; a failed cut records the pages with a difference as failed pages), `check_output` (schema, continuity, coverage and stop point of an agent output; converts the page numbers of the window file to the pages of the PDF), `record_result` (accepted window, one retry, failed page; deletes the window file), `failed_page_text` (`pypdfium2` text of the failed pages), `stitch` (drops the repeated items of overlaps; writes `OUT/pdf/ID/stitch.json`), `recovery_input`, `open_recovery` (one window file per gap and one copy per output side, with the page numbers of the window file), `check_recovery` (deletes the recovery window files) and `assemble` (writes `OUT/docling/ID.json`, its SHA-256 and `pdf_gaps` into `manifest.json`). Agents read window files with the pages of the PDF, never the PDF file; no code passes extracted text to them. Documentation: `kb/EXTRACT.md`. |
| `kb/docling_schemas.py` | Command `--out DIR` (required): writes `DIR/docling-items.json`, the JSON schema of one DoclingDocument item (`TextItem`, `TableItem`, `PictureItem`, `ProvenanceItem`, `BoundingBox`, `RefItem`, `DocItemLabel` and each model that they reference) from the installed docling-core, with the key `docling_core_version`. The prompts `skills/knowledge-curation/agents/pdf.md` and `pdf-recovery.md` name the file `skills/knowledge-curation/agents/docling-items.json`. Run it again after an update of docling-core. |
| `kb/load_sources.py` | `--source-list FILE --out DIR --db FILE [--mode MODE] [--domain ID] [--domain-label TEXT] [--add-domain] [--archive DIR] [STEP ...]`. Steps `spans` (span maps `OUT/spans/` from the DoclingDocument files), `seed` (the one `kb_domain` row of `--domain`, default the key `domain` of `kb.json` in the folder of `--db`, and the `kb_namespace` rows) and `load` (one document `doc:ID`, one edition `ed:ID`, one section and the passages per entry). `seed` and `load` run in one transaction. |
| `kb/rdfimport.py` | Commands `count FILE...` and `write --db DB FILE SECTION --domain D [--base IRI] [--update]`: `rdflib` reads an RDF/XML or Turtle file; the command writes passages, entities, meanings, forms and facts that cite the section. `--domain` is required; the domain row must exist. |
| `kb/build.py` | `--db FILE --source-list FILE --out DIR --max-ocr-agents N` (required), `--short-pdf-pages N` (default 4) and `--domain ID --domain-label TEXT` (for `seed` and `rdfimport`). The file `kb.json` in the folder of `--db` holds the keys `domain` and `domain_label`: without `--domain`, the command takes `domain`; without `--domain-label`, it takes `domain_label` when the domain equals `domain`, else the domain; an explicit option wins. Runs the code steps `init`, `extract`, `plan`, `seed`, `pdf-stitch`, `pdf-assemble`, `spans`, `load`, `verify-extraction` (the extraction record of each edition with a DoclingDocument file or of class `structured` and `kb/ontology.py` `verify_extraction`, function `verify_extractions`; the text file of a structured edition is the RDF/XML source file, or the RDF/XML copy `OUT/terms-input/ID.rdf` of a Turtle source file, function `rdf_text`), `rdfimport` and stops before each agent step: `pdf` (while a window of a PDF is open; each run first checks the output files of the open windows, then cuts the window file of each open window that has none; `next.inputs` holds the windows, `max_ocr_agents` and the prompt file `skills/knowledge-curation/agents/pdf.md`; each window holds the keys of `kb/extract.py` `next_windows`, with `sequence_end_page` (last page of the sequence counted in the window file, or null) and `page_sizes` (`[width, height]` in PDF points of each page of the window file) and no path of the original PDF), `pdf-recovery` (while a PDF with failed pages or unresolved overlaps has no recovery output; the recovery input holds the recovery window file around each gap, the copies of the outputs before and after the gap with the page numbers of the window file, `dropped`, `overlaps`, `failed_pages`, no path of the original PDF and no path of `stitch.json`; prompt file `skills/knowledge-curation/agents/pdf-recovery.md`) and `terms`, `decision-review`, `meanings`, `facts`, `checks` (until the marker file `OUT/agent-done/STEP.json` exists; `next.inputs` holds the skill file, the database, the source list, the output folder, `max_ocr_agents`, the domain and the prompt file `skills/knowledge-curation/agents/STEP.md`; step `terms` also gets `documents`, one entry for each file of `manifest.json` with its term input file, format and map, function `term_documents`; a structured source gets its RDF/XML text file and the map `OUT/terms-input/ID.map.json`; the command writes a passage for each span of the text file without a passage of step `rdfimport`). The step `decision-review` has no marker file: the command writes the form decisions of `closure.decision_without_review` (rule decisions excluded; rules of `kb/triage_rules.json` and of `triage_rules.json` in the folder of `--db`, function `check_rules`) into the batch files `OUT/work/decision-review/N/batch-K.json` and stops while a batch has no output file; `next.inputs.batches` holds `input`, `output` and `count` of each batch, and the prompt file is `skills/knowledge-curation/agents/decision-review.md`. State file `OUT/build-state.json`: `status` (`waiting` or `complete`), `finished`, `records`, `next` and the options of the run, with the resulting domain and label. A later run repeats no finished step. A later run with other options and the same `--out` gives exit code 2. A failed code step gives exit code 2. |
| `kb/benchmark.py` | Commands `run --db FILE --out DIR [--profile FILE] ...`, `rescore RUN_DIR` and `version [--write]`. Measures M1 `gate_defects`, M2 `grounding`, M3 `coverage`, M4 `structure`, M5 `gold_comparison`, M6 `questions`, M7 `sample_check`, M8 `reproducibility`, M9 `variants`, M10 `seeded_defects` (code only), M11 `cost` (the agent calls that the run made). Variant kinds `skill`, `baseline` and `export`; with agents on, M1 to M7 run on each variant. Example profile `kb/ontology-engineering/example.json`; measure code digests `kb/benchmark/version.json`. |
| `kb/catalog.py` | `find` (exact, keyword, phrase, vector; filters subject, publisher, edition, source, kind, discipline, publication type, as-of, scope, applicability), `links`, `reindex`, `jsonl`, `triples` (N-Triples with `urn:engineering-pilot:` IRIs) and `restore`. Every command needs `--db FILE`; the option has no default. |
| `kb/row_write.py` | Function `write` (insert, insert of a query result, update, delete) sets the row time columns `_created_at` and `_last_updated_at`. Function `add_time_columns` and command `--db FILE add-time-columns` add the row time columns to each table without them; the existing rows keep null. |
| `kb/update_kbs.py` | Command update-kbs: `--db USER_DB --package-db PACKAGE_DB --installed-at TIME [--output TARGET_DB]`, one `--db`, `--package-db` and `--output` for each database. For each package row: adds the row when `_created_at` is after `installed_at` and the user database holds no row with its key; writes the package row over a user row with `_last_updated_at` before `installed_at`; keeps a user row with `_last_updated_at` at or after `installed_at` and lists it as a conflict when the content differs; keeps a user row with null `_last_updated_at` and lists it as a conflict when the content differs (a row of a tool before the row time columns: no row time tells a user change from a package change); adds back no row that the user deleted. It deletes no row. It creates the missing package tables, then adds the missing package columns, then creates the missing package indexes and views. The result gives `next_installed_at`, the install time for the binding after the merge. `installers/multiclient/adapter/project_upgrade.py` runs it for the database choice `update`. |
| `kb/promote.py` | Local selection of a candidate database: retention check against the previous snapshot, `test_knowledge.py` run, atomic pointer update. |
| `kb/compare.py` | Compares evidence available to one synthetic review with and without retrieval. |
| `kb/table72.py` | Address lookup in `kb/rework/continuation/table72-addresses.jsonl`. |
| `kb/resource_private.py` | Owner-only private SQLite file: `private_record`, `private_reference`. |
| `kb/resource_mcp.py` | Read-only MCP server over stdio with tools `discover`, `select`, `get`, `evaluate`, `source`. |
| `kb/controlled_language.py` | Private English edition: `build`, `promote`, `rollback`, `lookup`, `inspect-candidate`. Schema `kb/controlled_language.sql`: `metadata`, `unit`, `reference`, `term`. |
| `kb/project.sql` | Project run tables: `inference_run`, `project_applicability`, `project_observation`, `inference_conclusion`, `evaluated_premise`, view `conclusion_trace`. |
| `kb/source_representation.sql` | `source_representation` table. |
| `kb/seed.json`, `kb/example.json` | Seed evidence and rules for `build`; example case for `infer`. |
| `kb/RELATIONAL.md`, `kb/RESOURCES.md`, `kb/EXTRACT.md` | Operator documentation of the statement layer, of the resource layer and of the extraction. |

## kb/ontology.sql, kb/ontology.py, kb/reasoning.py, kb/owl2rl.py

| File | Content |
|---|---|
| `kb/ontology.sql` | Tables `kb_namespace`, `src_source_passage`, `kb_domain`, `kb_entity`, `kb_meaning`, `kb_lexical_form`, `kb_meaning_form`, `src_entity_occurrence`, `kb_reasoning_run`, `kb_fact`, `kb_inference_rule`, `kb_rule_exception`, `kb_fact_trace`, `kb_fact_premise`, `src_edition_watch`, `kb_ontology_release`, `tmp_build_form_decision`, `tmp_build_term_candidate`, `hist_record_withdrawal`, `src_extraction_record` (with `verified_on` and `span_count`), `tmp_build_decision_review` (key columns of `tmp_build_form_decision`, `reviewer`, `reviewed_on`). Views `current_entity`, `current_fact`, `current_meaning` (records active at the as-of date of the connection, through the SQL function `as_of_date()`), `passage_citation`, `entity_label`, `entity_definition`, `relation`, `fact_explanation`, `fact_source_passage`; closure views `unresolved_occurrence`, `untriaged_candidate`, `ambiguous_occurrence`, `entity_without_definition`, `pointer_meaning`, `meaning_without_label`, `fact_unknown_term`, `decision_without_review` (form decisions with no `tmp_build_decision_review` row); coverage views `document_without_recognition`, `document_without_term_run`, `cited_passage_without_summary`, `document_without_extraction`; structure views `class_without_superclass`, `declaration_predicate` (the fixed names `rdf:type` and `rdfs:isDefinedBy`; the view reads no table), `entity_without_relation`, `property_without_domain`, `property_without_range` (object and datatype properties), `shared_canonical_label`, `superseded_rule_open`, `declaration_property_with_domain`, `property_axiom_on_non_property`, `entity_with_two_names` (entities whose current meanings hold two or more forms of the language `zxx` with a colon and different normalized strings), `type_from_domain_only`. |
| `kb/ontology.py` | Every command needs `--db FILE`. `open_db(FILE, MODE)` opens the file in mode `init` (creates the file; stops when the file exists), `load` (inserts new rows, keeps existing rows), `update` (`--update`: changes existing rows), `overwrite` (`--overwrite --archive DIR`: archives the file, then creates it again) or `read` (read-only). `create` writes no `kb_domain` row. Commands `init` (create and migrate), `load` (insert; fill of null passage digests, summaries, occurrence meanings and `valid_until` of meanings, entities, facts and rules; candidates), `load-owl2rl` (new rule version on change; `--valid-from` closes the earlier version), `withdraw` (removal of form attachments, occurrences, decisions and candidates with a kept record), `reason`, `explain`, `query`, `cq` (PASS, FAIL, LOOKUP by quoted identifier, form or value, matching pattern, label concatenation, or a start that the `-- question:` line does not name), `closure`, `coverage` (with the key `document_shares`: `span_share` and `passage_without_occurrence_share` of each document and edition, function `document_shares`), `verify-extraction` (function `verify_extraction`: `text_sha256` of the file bytes, span count with the heading expression of each extraction record that holds that digest, `span_count` and `verified_on`; the workflow script runs the command, a checker never runs it), `structure` (with rule filter lint, stale OWL 2 RL rules, `--upper` and the `review` lists), `export-records`, `counts`, `triage-sample` and `triage` (rule engine `kb/triage.py`), `compare-editions`, `export-owl`, `check-owl`, `seal`, `verify`, `owl2rl-seed`, `gate` (function `gate`: `--out DIR` required; input paths from `--cq-file`, `--cq-expect`, `--maps-index`, `--map-root` and `--seed`; reads the option values from `checks.json`, runs the fixed check list, writes `DIR/gate.json` with the sections `source` (checks on a copy in memory with no derived fact: `closure`, `coverage`, the source sets of `structure`, `quote_check` and `support` per document of the map index (function `index_document`: the document of the passages `psg:ID:`, also when the map names no passage of the database), `verify`, the rebuild check of `rebuild_check`, `cq` level `L1`) and `derived` (`kb_reasoning_run` with its `run_id`, the derived sets of `structure`, `check_owl`, `cq` level `L2`, the count of `kb:violates` facts), and each defect list to `DIR/defects/`; record `options` `NONSTANDARD` when the KB file differs from `checks.json` in the folder of `--db` or the triage rule file differs from `kb/triage_rules.json`; the key `checks` names the KB file and the generic file `kb/checks.json` with their SHA-256). `load` also takes extraction records and decision reviews (list `decision_reviews`); `load` refuses the list `triage_rules` and a decision with `triage_rule_id`; `export-records` writes the decision reviews, and `withdraw` of a decision removes them. `upgrade` brings an earlier layer to the current schema; `upgrade_extractions` adds the columns `verified_on` and `span_count` of `ontology.sql` to an `src_extraction_record` table without them; `drop_removed_tables` drops the views `triage_rule_unchecked` and `shared_reason` and the tables `triage_rule` and `triage_assignment` of an earlier layer and keeps their rows in `hist_record_withdrawal`; `upgrade_decisions` moves each form decision from the key `form_id` to the key `document_id`, `normalized`, `language`, `written_form`, and `create` then sets `PRAGMA user_version=5`. `use_as_of` registers `as_of_date()` with the as-of date: the option `--as-of`, else the key `as_of` of `checks.json` in the folder of the database (`passages.checks_as_of`). `schema_views` creates the views of `ontology.sql` that the database stores with another text or lacks, and the views that read them, as temporary views of the connection; `closure`, `structure` and the other read commands with an as-of date call it and report the views under `schema_views`. `closure` reports the sets `triage_rule_unchecked`, `decision_without_review` and `shared_reason`; `closure` computes the three sets in code with the rules of `triage_rules.json` in the folder of `--db`, and leaves out the decisions that a rule gives. `structure` reports the set `declaration_without_isdefinedby`: each declaration predicate with no current fact `rdfs:subPropertyOf rdfs:isDefinedBy`; the command reads the predicates from `--declaration`, else from the key `declaration` of `checks.json`. `closure`, `coverage` and `structure` read their option values (`as_of`; `structure` also `declaration` and `upper`) from the generic file `kb/checks.json`, then from `checks.json` in the folder of `--db`; a key of the KB file replaces the same key of the generic file (`passages.read_checks`, `passages.check_options`) and print the record `options`; its `status` is `NONSTANDARD` when a value of the run differs from the value of `checks.json` or when no `checks.json` exists, else `STANDARD`. `closure`, `coverage` and `structure` return every record of each list; the command writes the records to the file of `--defects FILE` (required) and prints the counts (`split_defects`, `write_defects`). |
| `kb/triage.py` | Rule engine of the bulk triage rules. The rules and their sample records live in `kb/triage_rules.json` (`--rules FILE` gives another file); git keeps its versions, and the database holds no triage rule. Choice: a rule engine with a versioned rule text file, not one function per rule. Reason: each rule test is a combination of a fixed set of mechanical conditions (`noise`, `method`, `language`, `document_id`, `prefix`, `passage_prefix`, `max_occurrences`), and the rules are data of one knowledge base. Functions `read_rules` (file check), `matches`, `strings` (distinct normalized strings of the candidates without meaning that match a test), `unchecked` (rules with strings and without a valid sample), `decisions` (the form decisions that the rules give), `sample` (reproducible sample by SHA-256(seed + string)) and `apply` (writes the decisions of each rule with a valid sample for the untriaged candidates). |
| `kb/reasoning.py` | `compile_pattern` (triple patterns to SQL), `validate` (rule body reads facts through `active_fact` only), `check_negation`, `check_stratification`, `reason` (stratum S runs the rules of strata up to S to a fixed point, trace per derived fact, head predicate check, stability check of negations), `explain`. |
| `kb/owl2rl.py` | 76 rule records for the OWL 2 RL/RDF rules of tables 4 to 9 of OWL 2 Profiles section 4.3, and the statement-layer seed that the rules cite. |
| `kb/passages.py` | Commands `terms` (candidate terms by parser and statistical methods, with span, spread, noise class and load records), `cut` (spans with digest and key; HTML, Markdown, text, RDF/XML), `map` (map skeleton), `inspect` (text extraction quality), `find` (pattern recognition with domain-tree resolution, candidate terms, stop forms and source resolutions), `quote-check` (meanings whose definition is not found in the text of the cited span after white space normalization and case folding; a meaning with an empty definition enters no count), `support` (meanings whose span is short or holds no form of the meaning). `quote-check` and `support` print the count of definitions of the document (`--document ID`, else each document of the passages of the map), the count checked, the count skipped with the causes `no_map_entry` and `no_digest`, and the status `PARTIAL` for a skipped count above 0, else `ALL_CHECKED`. `find`, `quote-check` and `support` read the meanings that are current at the as-of date (`--as-of`, else the key `as_of` of `checks.json` in the folder of `--db`). `terms`, `quote-check` and `support` read their option values from the generic file `kb/checks.json`, then from `checks.json` in the folder of `--db` (`read_checks`, `check_options`): the keys `as_of`, `terms.min_count`, `support.min_words` and `support.min_share`. Each of the three commands prints the record `options` with the status `STANDARD` or `NONSTANDARD`; `quote-check` and `support` print it in the output, `terms` prints it on stderr. |
| `kb/requirements-reasoning.txt` | Pinned versions of `owlrl` and `rdflib` for `check-owl`. `pyproject.toml` declares both libraries; `uv sync` installs them. |

`resource_store.ONTOLOGY_TABLES` lists the ontology tables; `public_only` accepts them and the tables of `REMOVED_ONTOLOGY_TABLES` (`triage_rule`, `triage_assignment`), so that `init` can drop these tables. `distribution_digest` does not cover them. `resource_rules.contract` refuses a withdrawn case rule. `resource_rules.replay` adds `passage_id` to each step citation when the layer exists.

The shipped database `kb/engineering/engineering.sqlite3` holds the migrated layer: 2,702 `src_source_passage`, 25 `kb_domain`, 427 `kb_entity`, 427 `kb_meaning`, 616 `kb_lexical_form`, 658 `kb_meaning_form`, 44 `kb_inference_rule` of kind `case`. It holds no fact, no OWL 2 RL rule and no release seal.

## Gaps for an ontology (state at base commit 41bc16e)

The ontology layer addresses gaps 1 to 7 below. Remaining limits are listed in `kb/ONTOLOGY.md`.

1. No table holds an entity or concept separate from a statement. `subject` is a tree of topics, not a class hierarchy.
2. No table separates a written form, a meaning (sense) and an entity. `term_alias` links a label straight to a statement.
3. No relation table between entities. `statement_relationship` links statements only, and has no declared predicate vocabulary (no domain, range or characteristics).
4. Rules conclude Boolean predicates of a case. No rule derives a new stored fact, and no derived fact is stored with a trace.
5. `infer` evaluates premises with no negation, no variables and no joins.
6. `catalog.py triples` exports table rows as N-Triples with private IRIs. It exports no RDFS or OWL vocabulary.
7. No passage table: a section has a locator, and a statement has text. No table records an occurrence of a term in a passage.

## installers/

| Path | Action |
|---|---|
| `installers/multiclient/adapter/project_setup.py` | Commands `stage`, `apply`, `stage-disable`, `apply-disable`. Stages a plan in a separate directory, then applies it after approval by plan ID: versioned runtime copy under `.engineering-skills/runtime/VERSION-HASH12`, `binding.json`, `registry.json`, `run.py`, skill install through the pinned Skills CLI and a managed block in the client instruction file. `--adopt-installed` adopts skill copies from an earlier Skills CLI install. |
| `installers/multiclient/adapter/project_upgrade.py` | Commands `stage`, `apply`, `rollback`, `recover` for a runtime update of all registered clients. |
| `installers/multiclient/adapter/run.py` | Project helper. Reads `binding.json`, checks the runtime path, package version and database SHA-256, then runs one relative file of the runtime with `ENGINEERING_SKILLS_RUNTIME` and `ENGINEERING_SKILLS_BINDING` set. |
| `installers/multiclient/adapter/clients.json` | Ten clients with Skills CLI agent name, skill directory and instruction file. |
| `installers/multiclient/tooling/` | npm lockfile pinning `skills` 1.10.0 and the launcher `skills-npx.mjs`. |
| `installers/multiclient/tests/` | Installer fixtures. They need `SKILLS_CLI_PATH`. They build the package runtime with `scripts/package.py build` in a temporary folder. The variable `ENGINEERING_SKILLS_TEST_RUNTIME` selects a different runtime folder. |
| `installers/codex-cli/` | Earlier Codex CLI adapter: `setup.py` (`stage`, `apply`), `remove.py`, `run.py`. |

### Install defect and fix

1. Cause: the Skills CLI copies the directory of each skill (`skills/NAME/`). `skills/knowledge-curation/` held only `SKILL.md`. The commands that the skill text calls are in `kb/`, outside the skill directory. The helper `.engineering-skills/run.py` and `binding.json` are written only by `project_setup.py apply`, which needs a repository checkout, a built runtime and the npm tooling.
2. Fix: `skills/knowledge-curation/scripts/bind_runtime.py` and an identical copy in `skills/knowledge-search/scripts/`. The Skills CLI now installs the script with the skill. The script copies the files listed in `engineering-package.json` from a package root (`--runtime DIR`, or `--clone [URL]` through `git`) to `.engineering-skills/runtime/VERSION-HASH12`, copies `run.py`, and writes `binding.json`. The tree hash, runtime path and binding fields are the same as in `project_setup.py`. It never replaces a different runtime, helper or binding.
3. Checks: `tests/test_bind_runtime.py`; a local `npx skills add PATH --skill knowledge-curation` followed by `bind_runtime.py --runtime` and `run.py kb/knowledge.py --db .engineering-skills/runtime/VERSION-HASH12/kb/engineering/engineering.sqlite3 search FHWA-METHOD`.
