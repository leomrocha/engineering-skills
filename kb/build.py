"""Build an ontology knowledge base from a source list: run the code steps and stop before each agent step.

Separate workers can prepare one-source batches with `prepare-batch`, advance PDF windows and assembly with
`advance-batch-pdf`, retry corrected PDF recovery with `retry-batch-pdf-recovery`, inspect them read-only with
`inspect-batch`, mark reviewed batches with `mark-batch-ready`, and import one batch at a time with `import-batch`.
See `kb/SOURCE-BATCHES.md`.

Command: uv run python -B kb/build.py --db FILE --source-list FILE --out DIR --max-ocr-agents N
         [--short-pdf-pages N] [--domain ID] [--domain-label TEXT] [--extractions DIR] [--cq-file FILE]
         [--cq-expect FILE] [--wait-for-reviewed-maps | --no-wait-for-reviewed-maps] [--language-check MODE]
         [--rerun STEP] [--recovery] [--locations N]
         kb/build.py locations --out DIR --form TEXT [--document ID] [--locations N] [--characters N]
         kb/build.py meaning-batches --db FILE --out DIR
The first four options are required. --db is the database file, --source-list the JSON Lines source list of
kb/acquire.py, --out the output folder, --max-ocr-agents the largest count of PDF agents that run at the same time.
--short-pdf-pages (default 4) is the page count of a short PDF and the maximum page count of a window (kb/EXTRACT.md).
--domain is the kb_domain row of the knowledge base and --domain-label its label; steps seed and import use them.
The file kb.json in the folder of --db (the KB folder) holds the keys domain and domain_label. Without --domain, the
command takes the key domain. Without --domain-label, the command takes the key domain_label when the domain equals
the key domain, else the domain (kb/load_sources.py kb_domain). An explicit option wins over the key. The command
writes the resulting domain and label into OUT/build-state.json, and step seed writes them into the kb_domain row.
--extractions is the folder of the Docling extractions of the knowledge base. Steps extract and pdf-assemble copy each
DoclingDocument file that they write to DIR/<id>.json and write the location of the copy into the key extraction of
the entry of the source list (kb/extract.py record_extractions). Without --extractions, the command takes the key
extractions of kb.json in the KB folder (kb/extract.py kb_extractions): a path relative to the KB folder, for example
"../../sources/ontology-engineering" in kb/ontology-engineering/kb.json. Without the option and without the key, the
folder is $PWD/_local/sources/NAME: $PWD is the current working directory and NAME is the name of the KB folder. An
explicit option wins over the key. A state of OUT/build-state.json with extractions null takes the folder of the key
or the default folder: the command writes the new value into the state and gives no exit code 2. Without the option
and without the key, a state with a folder keeps that folder: a resume from another working directory uses the
folder of the first run. --cq-file is the
competency query SQL file and --cq-expect its expectation file; step gate gives them to
kb/ontology.py gate. Without --cq-file, the gate checks cq get the status ERROR. The command writes both files into
OUT/build-state.json (keys cq_file and cq_expect). A later run without --cq-file or --cq-expect takes the stored value.
--wait-for-reviewed-maps makes step maps wait until the user sets kb:status reviewed in each map file (section Map
review); --no-wait-for-reviewed-maps sets the automated default again. The command writes the value into
OUT/build-state.json (key wait_for_reviewed_maps); a later run without either option takes the stored value. The
default is automated: the import runs on a map with kb:status proposed. A new value has an effect on a finished step
maps only with --rerun maps.
--language-check MODE gives the answer of the user to the language check warning (section Language check): wait (wait
for the user) or log (log only). The agent asks the user at the start of the build. The command writes the value into
OUT/build-state.json (key language_check); a later run without the option takes the stored value. A new value has an
effect on a finished step language-check only with --rerun language-check.
--recovery is a request of the user: after step gate, the agent step recovery reads the error document and tries to
recover each failed file and to link each record, one by one (section Error document). The command writes the key
recovery true into OUT/build-state.json until the step finishes. Without the option, the step does not run.

Steps, in this order. Code steps run in this command. Agent steps run outside it.
  init          Code. Create --db with kb/ontology.py (open_db mode init) when the file does not exist.
  extract       Code. kb/extract.py extract: DoclingDocument files of HTML and Markdown sources, row files
                OUT/rows/ID.jsonl of database sources (SQLite files, kb/EXTRACT.md section "Database sources") and of
                table sources (CSV, TSV, XLSX, XLS, Parquet, .tabs, ClaML XML and generic JSON files, kb/extract.py
                table_rows, manifest key table), manifest.json with the PDF metadata (key pdf). Docling reads text
                documents, image documents and PDF files only: a database source, a table source and an RDF source
                get class structured and no DoclingDocument file. The record of the step holds database_gaps: the
                key database_gaps of manifest.json for each database source with a truncated table or a table
                without a row key (database_gaps), and the keys extracted and kept of manifest.json (the ids that
                the run extracted anew and the ids of the kept entries). kb/extract.py writes the lines of step
                extract of the error document (section Error document).
  plan          Code. kb/extract.py plan --short-pdf-pages N: OUT/pdf/<id>/plan.json with the sequences of each PDF.
  seed          Code. kb/load_sources.py seed: the row of --domain and the namespace rows.
  pdf           Agent. The command first checks each output file that exists for an open window (kb/extract.py
                check_output) and records the result (record_result: accept, retry or failed page; deletes the
                window file). Then it lists the open windows and cuts the window file of each (open_windows). It
                stops while a window is open: next.inputs holds the windows, max_ocr_agents and the prompt file.
                Each window holds sequence_end_page (the last page of the sequence, counted in the window file, or
                null when the sequence ends after the window) and page_sizes ([width, height] in PDF points of each
                page of the window file, from the manifest), besides the keys of kb/extract.py next_windows.
                Each window goes to one extraction agent, which reads the window file and writes the output file of
                the window.
  pdf-stitch    Code. For each PDF of pdf_work: the text of the failed pages and the code stitch (kb/extract.py
                stitch). When the named step of the newest rerun lies before step pdf (init, extract, plan, seed;
                rerun_step), the step works only on each PDF whose manifest entry holds no docling value; else on
                each PDF. The record of the step holds the stitched PDFs.
  pdf-recovery  Agent. For each PDF that needs a recovery (recovery_input): the command checks the recovery output
                once when it exists (check_recovery) and records the result. It stops while a PDF needs a recovery
                and its recovery output does not exist: next.inputs holds the recovery input of each such PDF, with
                the window files around each gap and the copies of the outputs on both sides, with the page numbers
                of the window file (open_recovery).
  pdf-assemble  Code. For each PDF of pdf_work (the rule of step pdf-stitch): kb/extract.py assemble writes
                OUT/docling/<id>.json, its SHA-256 and pdf_gaps into manifest.json. The record of the step holds
                pdf_gaps of each PDF: the result of assemble for an assembled PDF, and the manifest key pdf_gaps for
                a kept PDF. Each gap gives one line of the error document (log_pdf_gaps).
  spans         Code. kb/load_sources.py spans: the span files, the map files OUT/spans/maps/ID.json and the map
                index OUT/spans/maps/_index.json in the format that kb/ontology.py gate reads.
  load          Code. kb/load_sources.py load: documents, editions, sections and passages.
  verify-extraction
                Code. For each edition with a DoclingDocument file (OUT/docling/ID.json) or of an RDF source
                (RDF/XML text file, rdf_text): the extraction record of the edition (tool kb/passages.py, arguments
                `cut --format docling` or `cut --format rdf`, text_sha256 of the text file), then kb/ontology.py verify_extraction, which sets
                span_count and verified_on (verify_extractions).
  language-check
                Agent. The language of each source without the key language in the source list (section Language
                check). The command stops while a source waits for the agent check, while the mode of the step is
                unknown, or, in mode wait, while the check of a source is not sure. next.inputs holds the sources
                (language_inputs), the mode, the result file OUT/language-check.json and the prompt file
                skills/knowledge-curation/agents/language-check.md.
  maps          Agent. The column map of each table source and database source with publisher columns (CSV, TSV,
                XLSX, XLS, Parquet, generic JSON, SQLite; kb/table_import.py source_schema map). The map file is
                KB/maps/ID.csvw.json in the folder of --db, in the CSVW format of kb/table_import.py. The command
                stops while a source needs a map (maps_stop): a map that is missing, invalid, stale (another
                kb:source_sha256) or rejected, a map of a generic JSON source without kb:status reviewed, or, with
                --wait-for-reviewed-maps, a map with kb:status proposed.
                next.inputs holds maps (kb/table_import.py map_input: id, file, source_sha256, map, status and each
                table with its columns, row count and sample rows), wait_for_reviewed_maps and the prompt file
                skills/knowledge-curation/agents/maps.md. The map agent writes each missing map from the header and
                the sample rows with kb:status proposed. A source that the agent cannot map goes into the list
                open_work ({"id": ID, "reason": TEXT}) of the marker file OUT/agent-done/maps.json (next.marker,
                maps_open_work); the step then waits no more for that source, and step import writes one line of
                the error document for it, with the reason of the agent. The record of the step holds the status of
                each map.
  import        Code. The code import of each structured source (import_structured), before each agent step that
                reads records. An RDF source (a suffix of kb/extract.py STRUCTURED): kb/rdfimport.py write --domain
                DOMAIN; an RDF source with a node of the type sssom:MappingSet (kb/sssom.py is_mapping_set_file,
                once per source edition: mapping_set_source): kb/table_import.py import_sssom_rdf, one fact per
                mapping record; the other triples of that file give one line of the error document. A table
                source or a database source: kb/table_import.py import_source on its row file, with the fixed
                schema of ClaML, .tabs and SSSOM, or with the map file of step maps. A SQLite file of an
                engineering-skills knowledge base (schema knowledge_base) gets no import and no merge. The key
                imported of the build state holds {source id: digest}, outside the key records, so that rerun_from
                keeps it. The digest is the source_sha256 of the manifest entry, with " rows ROWS_SHA256" for a source
                with a row file and " map MAP_SHA256" for a source with a map. The step imports a source when imported holds no equal digest for its
                id, or when the named step of the newest rerun is import. After each import the step sets the
                digest. A map with a status that stops the import (kb/table_import.py map_blocks) or a failed RDF
                import (kb/rdfimport.py write) gives no import and one line in the error document OUT/errors.jsonl
                (section Error document); the step continues with the next source. Each row that fails gives one
                line too. A source with an error of the whole file of step extract or verify-extraction gets no
                import. A new import of a source replaces the lines of its earlier import (kb/error_document.py
                clear) and closes the records that the new import gives no more (kb/table_import.py, section New
                import).
                The record of the step is {"files": [imported ids], "kept": [ids without a new import]}, with the
                keys rows ({id: {rows, failed}} of each imported row source), knowledge_bases (ids) and not_imported
                ({id: reason}) when they hold a value. A build state of an earlier version has no key imported: the
                step imports each source one time and writes the key.
  clear-derived Code. kb/reasoning.py clear_derived: deletes the derived facts, the traces and the reasoning runs of an
                earlier step reason (section Reasoning steps below).
  terms, decision-review, meanings, facts, link, checks
                Agent. The steps of skills/knowledge-curation/SKILL.md. The command stops at the first of them
                that has no marker file OUT/agent-done/STEP.json or whose check (below) finds remaining items.
                next.inputs holds the skill file, the database,
                the source list, the output folder, max_ocr_agents, the domain and the prompt file of the step
                (prompt: skills/knowledge-curation/agents/STEP.md, AGENT_PROMPTS). The agent of the step writes
                the marker file when the step ends. Step decision-review has no marker file (section below).
                Step terms also gets next.inputs.documents: one entry for each file of manifest.json
                (term_documents, section below). The steps terms, decision-review, meanings and facts skip the
                structured sources (section Structured sources). Step link checks the records of the code import
                and links them to existing records (section Step link).
  load-owl2rl   Code. The OWL 2 RL rules of kb/owl2rl.py (section Reasoning steps below).
  reason        Code. kb/reasoning.py reason: the derived facts at the as-of date (section Reasoning steps below).
  gate          Code. kb/ontology.py gate on --db (section Step gate below). Then the command writes the report
                OUT/errors.md of the error document (section Error document).
  recovery      Agent. Only on a request of the user (--recovery), after step gate (section Error document).

Reasoning steps. The steps load-owl2rl and reason run after the agent steps, so the reasoner reads the asserted facts
of build step 1 (skills/knowledge-curation/SKILL.md, section "Step order"). The as-of date of both steps is the key
as_of of the checks.json of the KB folder (kb/table_import.py stated_as_of). Without this key, both steps run without a
date: as_of of the record is null, a new rule version gets no start date, each fact takes part with its own dates, and
the record of step reason names the used records with dates (note, dated, periods_apart). Step load-owl2rl
first writes the statement records of the OWL 2 RL rule tables (kb/owl2rl.py source_seed: one document, one edition,
one section and one statement for each table) when the database lacks them (write_owl2rl_statements). Then it runs
kb/ontology.py load_owl2rl with the as-of date as valid_from: a rule of the code that the database holds in an
earlier form gets a new version from the as-of date, and the earlier version ends at that date. The record of the
step holds the rule count, the added rule versions and the count of written statement records. Step reason runs
kb/reasoning.py reason at the as-of date: it deletes the derived facts of an earlier run and derives the facts again
to a fixed point. The record of the step holds the run summary (run_id, as_of, rules, rounds, derived,
inconsistencies, derived_by_rule). Each kb:violates fact of the run is an inconsistency. View derived_fact_mark of
kb/ontology.sql lists each derived fact that depends on a record with a mark of a known unknown (kb/marks.py).
Step clear-derived runs before the agent steps. A later build round on the same database (a new --out) holds the
derived facts of the earlier round until this step deletes them. Then the checks of the agent steps (check_lists) and
the agents read asserted facts only (skills/knowledge-curation/SKILL.md, section "Step order"). The record of the step
holds the count of deleted rows of each table.

Structured sources. The code imports the whole structured source in step import; then one agentic loop (step link)
checks the records and links them to existing records. The steps terms, decision-review, meanings and facts skip the
structured sources: term_documents gives a structured source no text (reason IMPORT_REASON), review_texts gives no
text file of a structured source, and the check of these steps (check_lists with out) drops each row whose first
cell is a record of a structured source only (structured_items: the document, the passages of section sec:ID, the
meanings and the facts that cite them, and each entity whose meanings and subject facts all cite them).

Step link. A build without a structured source other than a knowledge base of engineering-skills finishes step
link with the record {"imported": 0} and no stop. Else the command stops at step link with next.inputs.imported (id, section and schema of each structured
source of manifest.json) and next.inputs.candidates: the file OUT/work/link/candidates.json with the link candidates
of kb/table_import.py link_candidates, and their count. The check of the step is the list shared_canonical_label of
structure (STEP_CHECKS). The prompt file is skills/knowledge-curation/agents/link.md.

Language check. The language of a source is, in this order: the key language of its entry in the source list
(kb/acquire.py --language); the language of the result of step language-check when the result is sure; else none
(source_language). The tag of a literal, a cell or a label of the source text comes before the language of the source;
a text without a tag and without a language of its source gets the tag und (kb/rdfimport.py and kb/table_import.py,
section Language; kb/passages.py --language). No code gives a text the tag en by default. Step language-check lists
each source of manifest.json (class docling or structured, except an engineering-skills knowledge base) without the
key language (language_sources). At the start of the build, the agent asks the user to choose the mode: wait (wait for
the user) or log (log only), and gives the answer with --language-check; the build state stores it (key
language_check). A new build (step init not finished) without a mode and with a source list entry without the key
language stops before step init at step language-check with next.inputs.mode null and the question
LANGUAGE_QUESTION (language_start_stop). A step with a source without language and without a mode stops in the same
way. The agent of the step reads a sample of the text of each listed source and writes the
result file OUT/language-check.json: {"sources": {ID: {"language": TAG or null, "sure": true or false, "by": "agent"
or "user", "reason": TEXT}}} (read_language_results). The step stops while a listed source has no result. Then, in
mode wait, the step stops while a result is not sure: next.inputs.unsure names these sources, and the agent asks the
user for their language and writes the answer with sure true and by "user" (the tag und when the user gives no
language). In mode log, the step finishes: the record of the step holds the warning LANGUAGE_WARNING and the sources
in the key undetermined. The record of the step holds mode, languages ({ID: TAG} of each source with a language) and
undetermined. Step import gives the language of each source to kb/rdfimport.py write --language and to
kb/table_import.py import_source; the digest of the key imported holds the language (import_digest). Step terms gives
each document the key language: the language of the source, else und. A key language that is no language tag stops
the build with a ValueError that names the source (source_language). An automated build without a user (kb/improve.py
probe builds, tools/improvement-loop) runs with --language-check log after unsure_language_results: each source without
a language gets a result that is not sure, by code. A build state that finished step import before step
language-check existed finishes step language-check with no check (reason LANGUAGE_EARLIER_STATE); the finished import
stays, and a check of the sources needs --rerun language-check.

Map review. The default is automated: step import runs on a map with kb:status proposed. With
--wait-for-reviewed-maps, step maps waits until each map file holds kb:status reviewed. A map with kb:status rejected
goes back to the maps agent. The map of a generic JSON source always waits for kb:status reviewed, for each value of
the option (kb/table_import.py map_blocks).

Step verify-extraction. The text file of an edition is the DoclingDocument file, or for an RDF source the RDF/XML
text file of rdf_text. rdf_text reads the source file with kb/rdfimport.py read_store (RDF/XML, N-Triples or Turtle).
An RDF/XML file and an N-Triples file stream into a TripleStore; a Turtle file loads whole into one rdflib Graph. For
an RDF/XML source file, the text file is the source file. For a Turtle source file and an N-Triples source file,
rdf_text writes the RDF/XML copy OUT/terms-input/ID.DIGEST.rdf (DIGEST: the first 16 characters of the SHA-256 of the
source file; for a file with a relative IRI, of this SHA-256 and the base IRI of the import, kb/rdfimport.py
source_base), because kb/passages.py format rdf reads RDF/XML only: rdflib
writes the copy of a Turtle file, and kb/rdfimport.py write_rdfxml writes the copy of an N-Triples file one subject at
a time. rdf_text writes the
copy only when no copy of the present source file exists: the order of the triples in an rdflib serialization changes
from one process to the next, and a new copy gets a new SHA-256. A changed source file gets a new copy, and rdf_text
removes the earlier copies of the ID. The extraction record of an edition
holds the tool kb/passages.py, the tool version `sha256 DIGEST` (DIGEST: the SHA-256 of kb/passages.py), the arguments
`cut --format docling` or `cut --format rdf`, the heading null, text_sha256 (the SHA-256 of the text file) and
extracted_on (the date of the step). kb/ontology.py load in mode load keeps an existing record with the same key. The
record of an RDF source with another text_sha256 belongs to an earlier text of the source: the step gives it the values
of the present text, and the result of the edition names the replaced digest in the key earlier_text_sha256. Then
verify_extraction counts the spans of the text file and sets span_count and verified_on. The step checks each edition,
also after the failure of another edition. An RDF file that read_store cannot read is an error of its edition.
The record of the step holds, for each edition, verified (the result of verify_extraction) or error. The key
without_text lists each file of manifest.json without a DoclingDocument file that is no RDF source, with the reason:
kb/passages.py has no cut of a file of that class, or of a row file (a database source or a table source). Each
edition with an error gives one line of an error of the whole file of the error document (record null, reason: the
edition and the cause). The step then finishes, and the build continues: steps language-check, terms, maps, import and
link leave the source out (FILE_ERROR_STEPS). The records of the other editions stay. An RDF source
that no syntax parses has an error of the whole file of step extract: the step gives its edition no check (record key
failed_files).

Term documents (term_documents). The step terms gets one entry for each file of manifest.json: id, document_id,
edition_id, class (the class of manifest.json), source (the source file), text (the file that kb/passages.py terms
and find read, or null), format (docling or null), map (the map file from span key to passage ID, or null) and
reason (null, or the cause of a null text), language (section Language check), term_run (false when view
document_without_term_run holds the document, else true) and recognition (false when view document_without_recognition holds the document, else true). A
document without a passage has term_run true and recognition true, and its reason as before. A file of class docling has text OUT/docling/ID.json, format docling and
map OUT/spans/maps/ID.json. A file of class structured (an RDF source, a database source or a table source) has text
null and the reason IMPORT_REASON: step import reads it, and step terms skips it. A file of another class has text
null and a reason. A file of class docling with an error of the whole file of a step of FILE_ERROR_STEPS (section
Error document) has text null and the reason "error document: " with the reason of that error.

Step decision-review. A form decision is a row of tmp_build_form_decision. A rule decision is a form decision that a
triage rule gives (kb/triage.py); it needs no review. A reader agent reads the source text of a form decision and
tests its reason. The step gives each form decision of closure.decision_without_review (the form decisions without a
tmp_build_decision_review row, rule decisions excluded) to reader agents, in batches of REVIEW_BATCH_SIZE decisions.
The command writes each batch to OUT/work/decision-review/N/batch-K.json (N: the attempt number, K: the batch number)
and stops: next.inputs.batches holds, for each batch, the batch file (input), the output file of the reader (output,
OUT/work/decision-review/N/batch-K.out.json) and the count of decisions. A batch file holds the key decisions: for
each decision the key columns, decision, reason, the candidate row of tmp_build_term_candidate (or null), the
DoclingDocument file of the document (or null) and sources (function form_locations): the text files that hold the
written form, each with document_id, file, format (docling), occurrences (count), spans_total (count) and span_keys,
the keys of the spans that hold it. The search compares words of any script without case and diacritics (form_words).
The text file of a document is its DoclingDocument file (review_texts); a structured source has no text
file. A decision of a document searches the text file of its document. A decision without
document (document_id '', a decision of the merged list of all sources) searches the text files of all documents,
and documents_total counts the files that hold the form. A list holds at most LOCATION_LIMIT files and SPAN_KEY_LIMIT
span keys; --locations N gives another count for both, and 0 gives all (key locations of the state). When a list is
shorter than its total, the key more of the decision holds the command that gives the rest: kb/build.py locations --out DIR
--form TEXT [--document ID] [--locations N] [--characters N], which also prints the text around each occurrence. sources is null when the document has no text file, and an empty list when
no text file holds the written form. The command writes the output file of each batch whose decisions all have
docling null and no sources: one open_work entry per decision with the 4 key values and the reason
reason_without_text, which names the text files that the search read and the sources without a text file. The command gives no reader to such a batch. The reader writes the output file, a JSON object with the lists
decision_reviews (one review row per decision whose reason the reader confirmed) and open_work (entries as in the
marker file of an agent step), and loads it with kb/ontology.py load. While a batch of the last attempt has no output
file, the command stops with the batches without output file. When each batch has its output file, the command runs
the check of the step (STEP_CHECKS) with the open_work entries of the output files, writes
OUT/agent-checks/decision-review.2.json and finishes the step. The readers run once: the command writes no batches
of a second attempt. Each remaining decision without a covering entry becomes an open_work entry of the build state
(section Open work below).

Check of an agent step. When the marker file of an agent step exists, the command runs the check lists of the step
(STEP_CHECKS: lists of closure, coverage and structure of kb/ontology.py) on --db. A remaining item is a row of one
of these lists. An open_work entry of the marker file covers a remaining item when the entry holds: the key check
with the list name, the command name (closure, coverage or structure) or the name COMMAND.LIST; the key item with
the key of the row (the first ITEM_WIDTH cells of the row: a string for a key of one cell, a list of strings for a
key of more cells; a list of more cells covers the row when its first ITEM_WIDTH cells equal the key); and a
non-empty string reason or a non-empty list passages (the passages that the agent read). An entry of a structure item
(a row of class_without_superclass, property_without_domain, property_without_range or entity_without_relation:
STRUCTURE_ITEM_LISTS) covers the row only with a non-empty list passages. The command accepts the step
when each remaining item has a covering entry. The command writes the check result to OUT/agent-checks/STEP.N.json
(N: the attempt number): the key remaining holds the rows of each list without a covering entry, and the key
remaining_items holds the item key of each row, in the same order. The agent of a step runs once: the command finishes the step after the check, also when the check does not accept the step, and
continues with the next step. Each remaining item becomes an open_work entry of the build state (section Open work
below). The marker file stays. The records of the database stay unchanged. A build state of an earlier version can
hold a check that does not accept the step and no marker file: the command records the remaining items of that check
as open work and finishes the step. The as-of date of the checks is the key as_of of the checks.json of the KB
folder (kb/ontology.py rule). Without this key, as_of is null, each record counts, and the result file names the records
with a start or an end date (note, dated). The triage rules of closure come from
the file triage_rules.json in the folder of --db, when this file exists, and then from kb/triage_rules.json
(kb/triage.py RULES_FILE; check_rules). The record of an accepted step holds the result file and the counts.

Open work. The key open_work of OUT/build-state.json holds one entry for each remaining item of the last check of an
agent step that the check does not accept: step, check (COMMAND.LIST), item (the item key), row (the row of the list),
file (the check result file), reason (OPEN_WORK_REASON) and passages (an empty list). The record of the step holds
the count of its entries (key open_work). A later step reads no entry; the entries name the work that a later build
round can complete.

Step gate. The last step runs kb/ontology.py --db DB gate --out OUT --maps-index OUT/spans/maps/_index.json
--map-root out=OUT, with --cq-file and --cq-expect when the command gets them (run_gate). The gate writes
OUT/gate.json, OUT/gate.ttl and the defect lists OUT/defects/. It changes nothing in the database. The record of the
step holds the file gate.json, the arguments and the status of each check (SECTION.NAME). A failed check of the gate
leaves the step finished; the step fails only when the gate command fails. Without checks.json in the KB folder, the gate
runs with kb/checks.json, and the key note of the record names the absent file and the values that no file states. When
a later run gives another --cq-file or --cq-expect than the stored value, the command stores the new value and runs step
gate again with it.

Option --rerun STEP. The command runs STEP and each later step again (function rerun_from). It removes these steps
from the key finished and moves their earlier records aside under the suffix before-rerun-N (N: the number of the
rerun): the marker file OUT/agent-done/STEP.json, the check result files OUT/agent-checks/STEP.ATTEMPT.json and, for
step decision-review, each attempt folder OUT/work/decision-review/ATTEMPT. The key reruns of the state holds one
entry for each rerun: number, step, steps, suffix, the moved paths, and the earlier step_checks and records of the
steps. The open_work entries of the steps go. A rerun of an agent step also runs step clear-derived again, so the
agents read asserted facts only. The command stops with exit code 2 when a target path of a move exists, and moves
nothing then. The command moves files and deletes none.

Addition of a source. A person adds a source to a built knowledge base in 2 commands. First, kb/acquire.py writes a
new line of the source into the same --source-list file. Second, the person runs the same command of kb/build.py with
--rerun extract. The run keeps this work:
  1. The DoclingDocument file of each unchanged source (kb/extract.py keep rule; record of step extract: extracted
     and kept).
  2. The PDF windows and the agent outputs of each PDF: step pdf opens no window of a finished PDF.
  3. The assembly of each assembled PDF: steps pdf-stitch and pdf-assemble work only on each PDF without a docling
     value.
  4. Each record of the database.
  5. The import of each structured source with an unchanged digest (key imported).
  6. Each map file of the KB folder.
The steps plan, seed, spans, load and verify-extraction run again on each source. They are code steps that keep each
existing row and each existing file content. Step seed accepts a kb_domain row of a sub-domain of --domain
(kb/load_sources.py sub_domains). rerun_from moves the marker file and the check results of each agent step aside, and
each agent step waits one time. The check lists of the agent steps come from the database, so an item that a record
closed stays closed. The entry of each document of step terms holds term_run and recognition (section Term
documents). An entry with term_run true and recognition true needs no new term run, unless the items of the brief
name its document. The prompt file skills/knowledge-curation/agents/terms.md holds this rule (open work of lane
instructions). A move of OUT/docling/ID.json aside gives a new conversion or assembly of the source ID.
--rerun pdf-assemble assembles each PDF again.

Error document. Each code step appends each processing error to OUT/errors.jsonl (kb/error_document.py): one line
with step, source, record (null for an error of the whole file), reason and time. A new run of a step first removes
the lines of its earlier run. The lines come from:
  extract             each invalid source mark (for example a JSON file that does not parse), each file of class
                      unsupported, each metadata error (an RDF file that no syntax parses: an error of the whole
                      file) and each truncated table or table without a row key of a database source (kb/extract.py
                      entry_errors).
  load                each refused source (an error of the whole file) and each note on a stored edition
                      (kb/load_sources.py load). The record of the step holds the result of the program.
  pdf-assemble        each failed page, point not found and unresolved overlap of a PDF (log_pdf_gaps).
  verify-extraction   each edition with an error (an error of the whole file: record null).
  import              each map status that stops the import, each failed RDF import and each row that fails.
A later step gives no work to a source with an error of the whole file of step extract, load or verify-extraction
(FILE_ERROR_STEPS): steps verify-extraction (for an error of step extract or load), language-check, terms, maps, import and
link leave it out. The build continues to step gate. After step
gate, the command writes the report OUT/errors.md (kb/error_document.py write_report) and the key errors of the build
state (file, lines, sources). The user reviews the report. With --recovery, the command then stops at the agent step
recovery while the error document holds a line and the marker file OUT/agent-done/recovery.json does not exist:
next.inputs holds the skill, the database, the source list, the output folder, the domain, the line file (errors),
the report (report), the count of lines (lines) and the prompt file skills/knowledge-curation/agents/recovery.md. The
agent works on each line, one by one: it tries to recover each failed file and to link each record. It writes the
marker file {"step": "recovery", "producer": ..., "recovered": [...], "open_work": [...], "rerun": STEP or null}. The
command then finishes the step (error_recovery_stop): the record holds lines, marker, the counts of recovered and
open_work, and rerun. The key recovery of the state becomes false. The coordinator then runs the build command with
--rerun STEP when the marker names a step. A new --recovery after a finished recovery moves the marker file aside
(rerun_from) and runs the step again.

OUT/build-state.json holds: status (`waiting` or `complete`), finished (finished steps, in order), next (the
agent step to run next: step, inputs, marker; the inputs of each step hold command and runtime, the start of
each kb command and the package folder, also in a project with a runtime binding: step_commands), step_checks (agent step -> the result of each check of the step:
accepted, file, marker, attempt, counts, remaining_counts), open_work (section Open work), reruns (option --rerun),
imported (step import), wait_for_reviewed_maps (section Map review), language_check (section Language check),
recovery and errors (section Error document) and the options of the run
(db, source_list, max_ocr_agents, short_pdf_pages, domain, domain_label, extractions), cq_file and cq_expect (section
Step gate). A later run reads the file,
skips each finished step and continues with the first step that is not finished. One exception: when the state lists
step spans as finished and the map index OUT/spans/maps/_index.json does not exist (span files of an earlier
version), the command runs step spans again. A state with status complete also runs each step that it does not list
as finished. A later run with another value of one of these options stops
with exit code 2: the finished steps belong to the stored values. A code step that fails stops the run with exit
code 2 and stays unfinished.

Dependency order: load needs the span maps, and the span maps need the assembled DoclingDocument file of each PDF.
Therefore seed runs before the pdf stop and load runs after pdf-assemble.
"""
import argparse
import bisect
from contextlib import closing
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys

KB = Path(__file__).resolve().parent
sys.path.insert(0, str(KB))
import acquire  # noqa: E402
from catalog_ranking import UNSPACED  # noqa: E402
from checks import check_warning, record_stop  # noqa: E402
from collection_store import require_writer  # noqa: E402
import discovery  # noqa: E402
import error_document  # noqa: E402
import extract  # noqa: E402
import load_sources  # noqa: E402
import ontology  # noqa: E402
import owl2rl  # noqa: E402
import passages  # noqa: E402
import paths  # noqa: E402
import rdfimport  # noqa: E402
import reasoning  # noqa: E402
from relational import identity  # noqa: E402
import row_write  # noqa: E402
import settings  # noqa: E402
import sssom  # noqa: E402
import table_import  # noqa: E402
import triage  # noqa: E402

STATE_FILE = 'build-state.json'
# Options that the state file stores. A later run with the same --out gives the same values.
RUN_OPTIONS = ('db', 'source_list', 'max_ocr_agents', 'short_pdf_pages', 'domain', 'domain_label', 'extractions')
# Inputs of step gate that the state file stores. A later run without the option takes the stored value; a later run
# with another value stores it and runs step gate again (module text, Step gate).
GATE_OPTIONS = ('cq_file', 'cq_expect')
AGENT_DONE_DIR = 'agent-done'
SKILL = settings.value('SKILL', 'skills/knowledge-curation/SKILL.md')
CODE_STEPS = ['init', 'extract', 'plan', 'seed', 'pdf-stitch', 'pdf-assemble', 'spans', 'load', 'verify-extraction',
              'import', 'clear-derived', 'load-owl2rl', 'reason', 'gate']
# Steps before the agent steps, in this order. pdf, pdf-recovery, language-check and maps are agent steps; the others
# are code steps.
FIRST_STEPS = ['init', 'extract', 'plan', 'seed', 'pdf', 'pdf-stitch', 'pdf-recovery', 'pdf-assemble', 'spans', 'load',
               'verify-extraction', 'language-check', 'maps', 'import', 'clear-derived']
# Code steps after the agent steps, in this order (module text, Reasoning steps).
REASONING_STEPS = ['load-owl2rl', 'reason']
# The last step: kb/ontology.py gate (module text, Step gate).
GATE_STEP = 'gate'
TERMS_INPUT_DIR = 'terms-input'
# Arguments of the extraction record of a DoclingDocument file and of an RDF/XML text file (step verify-extraction).
DOCLING_CUT = 'cut --format docling'
# Reason of a database source or a table source without a text file: Docling reads no structured source.
ROW_FILE_REASON = ('class structured, row file: Docling reads no structured source; kb/passages.py has no cut of a '
                   'row file')
RDF_CUT = 'cut --format rdf'
# Reason of a structured source in the documents of step terms: the code import reads it (module text, Structured
# sources).
IMPORT_REASON = 'class structured: step import reads the source; the agent steps before step link skip it'
REVIEW_STEP = 'decision-review'
LINK_STEP = 'link'
AGENT_STEPS = {
    'terms': 'Find the terms of the passages and triage the candidates (named entity recognition).',
    REVIEW_STEP: 'Read the source text of each form decision that no triage rule gives and test its reason.',
    'meanings': 'Give each entity one record and each domain one meaning with a definition.',
    'facts': 'Record taxonomy, relations and rules as facts that cite a passage.',
    LINK_STEP: 'Check the records of the code import and link them to existing records.',
    'checks': 'Run the closure, coverage and structure checks and the gate, then correct the defects.',
}
# Agent steps that skip the structured sources (module text, Structured sources).
SKIPS_STRUCTURED = ('terms', REVIEW_STEP, 'meanings', 'facts')
MAPS_STEP = 'maps'
MAPS_PROMPT = settings.value('MAPS_PROMPT', 'skills/knowledge-curation/agents/maps.md')
LINK_DIR = 'work/link'
# Step language-check (module text, Language check): the step, its prompt file, the result file in OUT, the modes of
# the option --language-check, the question of the agent to the user and the warning of mode log.
LANGUAGE_STEP = 'language-check'
LANGUAGE_PROMPT = settings.value('LANGUAGE_PROMPT', 'skills/knowledge-curation/agents/language-check.md')
LANGUAGE_RESULT = 'language-check.json'
LANGUAGE_MODES = ('wait', 'log')
LANGUAGE_QUESTION = ('A source has no language. Choose the mode of the language check for the whole build: "wait '
                     'for the user" (--language-check wait) or "log only" (--language-check log).')
LANGUAGE_WARNING = ('the language of these sources is not known: their texts without a tag get the tag und; give the '
                    'language with kb/acquire.py --language and run the build again with --rerun language-check')
# Reason of the record of step language-check in a build state that finished step import before this step existed.
LANGUAGE_EARLIER_STATE = 'build state before step language-check'
# Reason of the results of an automated build (unsure_language_results): no user and no agent checks the language.
AUTOMATED_LANGUAGE_REASON = 'automated build without a user: no language check'
# Error document (module text, Error document): the steps whose errors of the whole file stop the work of each later
# step on that file (kb/error_document.py failed_files), the agent step recovery that runs only on a request of the
# user (--recovery), its prompt file and the steps with a marker file outside AGENT_STEPS.
FILE_ERROR_STEPS = ('extract', 'load', 'verify-extraction')
RECOVERY_STEP = 'recovery'
RECOVERY_PROMPT = settings.value('ERROR_RECOVERY_PROMPT', 'skills/knowledge-curation/agents/recovery.md')
RECOVERY_DESCRIPTION = ('Read the error document and try to recover each failed file and to link each record, one by '
                        'one.')
MARKER_STEPS = (MAPS_STEP, RECOVERY_STEP)

# Prompt file of the agent of each agent step, relative to the repository root. The key of .env is the name of the
# constant (kb/settings.py).
TERMS_PROMPT = settings.value('TERMS_PROMPT', 'skills/knowledge-curation/agents/terms.md')
MEANINGS_PROMPT = settings.value('MEANINGS_PROMPT', 'skills/knowledge-curation/agents/meanings.md')
FACTS_PROMPT = settings.value('FACTS_PROMPT', 'skills/knowledge-curation/agents/facts.md')
CHECKS_PROMPT = settings.value('CHECKS_PROMPT', 'skills/knowledge-curation/agents/checks.md')
DECISION_REVIEW_PROMPT = settings.value('DECISION_REVIEW_PROMPT', 'skills/knowledge-curation/agents/decision-review.md')
LINK_PROMPT = settings.value('LINK_PROMPT', 'skills/knowledge-curation/agents/link.md')
AGENT_PROMPTS = {'terms': TERMS_PROMPT, REVIEW_STEP: DECISION_REVIEW_PROMPT, 'meanings': MEANINGS_PROMPT,
                 'facts': FACTS_PROMPT, LINK_STEP: LINK_PROMPT, 'checks': CHECKS_PROMPT}
# Count of form decisions in one batch of step decision-review, and the work folder of the batches (in OUT).
REVIEW_BATCH_SIZE = 100
REVIEW_DIR = 'work/decision-review'
# Reason of the open_work entry of a decision with docling null (skills/knowledge-curation/agents/decision-review.md).
NO_SOURCE_REASON = 'the decision names no document file: no source text to read'
NO_LOCATION_REASON = 'no text file that the search read holds the written form'
# Default counts of the text files of one decision without document and of the span keys of one text file, in sources.
# The option --locations gives another count, and 0 gives all.
LOCATION_LIMIT = 50
SPAN_KEY_LIMIT = 100
# Characters of the span on each side of an occurrence in the reply of the command locations.
TEXT_CHARACTERS = 160
# Word of a written form and of a source text (form_words).
WORD = re.compile(f'[{UNSPACED}]|[^\\W_{UNSPACED}]+')
# Reason of the open_work entry of OUT/build-state.json for a remaining item (record_open_work).
OPEN_WORK_REASON = 'the agent step wrote no open_work entry with a reason or the passages read for this item'
CHECKS_DIR = 'agent-checks'
# Check lists of each agent step: command of kb/ontology.py -> list names. The lists come from the stop rule and the
# work of the prompt of the step. None: every list of closure, coverage and structure (key review excluded).
STEP_CHECKS = {
    'terms': {'closure': ('untriaged_candidate', 'triage_rule_unchecked'),
              'coverage': ('document_without_term_run', 'document_without_recognition')},
    REVIEW_STEP: {'closure': ('decision_without_review',)},
    'meanings': {'closure': ('unresolved_occurrence', 'ambiguous_occurrence', 'entity_without_definition',
                             'marked_meaning', 'meaning_without_label'),
                 'coverage': ('cited_passage_without_summary',),
                 'structure': ('shared_canonical_label', 'entity_with_two_names')},
    'facts': {'closure': ('fact_unknown_term',),
              'structure': ('class_without_superclass', 'entity_without_relation', 'property_without_domain',
                            'property_without_range', 'declaration_property_with_domain',
                            'property_axiom_on_non_property')},
    LINK_STEP: {'structure': ('shared_canonical_label',)},
    'checks': {'closure': None, 'coverage': None, 'structure': None},
}
# The structure lists of a structure item (skills/knowledge-curation/agents/checks.md, section Terms). An open_work
# entry of a row of these lists covers the row only with a non-empty list passages (entry_complete).
STRUCTURE_ITEM_LISTS = ('class_without_superclass', 'property_without_domain', 'property_without_range',
                        'entity_without_relation')
# Count of the first cells of a row that identify the item of a list. A list without a key here: 1.
ITEM_WIDTH = {'untriaged_candidate': 2, 'decision_without_review': 4, 'fact_unknown_term': 2,
              'shared_canonical_label': 3, 'declaration_property_with_domain': 2, 'property_axiom_on_non_property': 3,
              'superseded_rule_open': 2, 'type_from_domain_only': 2, 'violation': 2,
              'document_without_extraction': 2, 'rule_filter_warning': 3}


def read_state(out):
    path = Path(out) / STATE_FILE
    if path.is_file():
        return json.loads(path.read_text(encoding='utf-8'))
    return {'finished': []}


def write_state(out, state):
    """Replace OUT/build-state.json after the full text is written to a temporary file."""
    path = Path(out) / STATE_FILE
    temp = path.with_name(STATE_FILE + '.tmp')
    temp.write_text(paths.dumps(state, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    temp.replace(path)


def run_program(script, *arguments):
    """Run a kb script with the Python of this process. ValueError with its error output when it fails."""
    result = subprocess.run([sys.executable, '-B', str(KB / script), *map(str, arguments)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f"{script} {' '.join(map(str, arguments[:1]))} failed: "
                         f"{(result.stderr or result.stdout).strip()}")
    return result.stdout


def rerun_step(state):
    """The named step of the newest rerun: the key step of the newest entry of the key reruns of the build state, or
    None without an entry (module text, Addition of a source)."""
    reruns = (state or {}).get('reruns') or []
    return reruns[-1].get('step') if reruns else None


def keeps_assembled_pdfs(state):
    """True when the named step of the newest rerun (rerun_step) lies before step pdf in FIRST_STEPS. Steps pdf-stitch
    and pdf-assemble then work only on each PDF whose manifest entry holds no docling value."""
    return rerun_step(state) in FIRST_STEPS[:FIRST_STEPS.index('pdf')]


def pdf_work(out, state):
    """Steps pdf-stitch and pdf-assemble: the ids of the PDFs that the steps work on, and the manifest entry of each
    PDF. Result: (ids, {id: entry}). Without keeps_assembled_pdfs, each PDF of the manifest; else each PDF whose
    manifest entry holds no docling value."""
    entries = {entry['id']: entry for entry in extract.read_manifest(out)['files'] if entry.get('pdf')}
    keep = keeps_assembled_pdfs(state)
    return [source_id for source_id, entry in entries.items() if not (keep and entry.get('docling'))], entries


def language_sources(out, source_list):
    """The sources of step language-check (module text, Language check): a list of (manifest entry, source list entry)
    for each file of manifest.json of class docling or structured with an entry in the source list, except an
    engineering-skills knowledge base and a source with an error of the whole file of a step of FILE_ERROR_STEPS
    (kb/error_document.py failed_files). [] when manifest.json does not exist."""
    if not (Path(out) / 'manifest.json').is_file():
        return []
    entries = {entry['id']: entry for entry in acquire.read_source_list(source_list)}
    failed = error_document.failed_files(out, FILE_ERROR_STEPS)
    chosen = []
    for item in extract.read_manifest(out)['files']:
        if item.get('class') not in ('docling', 'structured') or item['id'] not in entries or item['id'] in failed:
            continue
        source = acquire.entry_path(source_list, entries[item['id']])
        if item['class'] == 'structured' and table_import.source_schema(out, item, source) == 'knowledge_base':
            continue
        chosen.append((item, entries[item['id']]))
    return chosen


def read_language_results(out):
    """The results of step language-check: {ID: {"language": TAG or None, "sure": bool, "by": TEXT, "reason": TEXT}} of
    the file OUT/language-check.json (module text, Language check), or {} when the file does not exist. The language
    of a result is in lowercase. ValueError for a result without the shape: a language that is no language tag
    (kb/acquire.py language_tag), a value sure that is no boolean, or sure true without a language."""
    path = Path(out) / LANGUAGE_RESULT
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    sources = data.get('sources') if isinstance(data, dict) else None
    if not isinstance(sources, dict):
        raise ValueError(f'{path}: give a JSON object {{"sources": {{ID: RESULT}}}}')
    results = {}
    for source_id, result in sources.items():
        if not isinstance(result, dict) or not isinstance(result.get('sure'), bool):
            raise ValueError(f'{path}: source {source_id}: give the keys language and sure (true or false)')
        language = result.get('language')
        if language is not None:
            try:
                language = acquire.language_tag(language)
            except ValueError as error:
                raise ValueError(f'{path}: source {source_id}: {error}') from None
        if result['sure'] and language is None:
            # TODO: the code after this check must handle the missing value
            check_warning(False, f'{path}: source {source_id}: a sure result needs a language')
        results[source_id] = dict(result, language=language)
    return results


def source_language(entry, results):
    """The language of a source (module text, Language check): the key language of the source list entry entry; else
    the language of its result of step language-check (results: read_language_results) when the result is sure; else
    None. A key language that is no language tag (kb/acquire.py language_tag) gives a warning, and the result decides."""
    if entry.get('language'):
        try:
            return acquire.language_tag(entry['language'])
        except ValueError as error:
            # TODO: the code after this check must handle the missing value
            check_warning(False, f"source list entry {entry['id']}: key language: {error}")
    result = results.get(entry['id']) or {}
    return result['language'] if result.get('sure') else None


def unsure_language_results(out, source_list, reason=AUTOMATED_LANGUAGE_REASON):
    """Write into OUT/language-check.json a result that is not sure (language null, sure false, by code, reason) for
    each entry of the source list without the key language and without a result (module text, Language check). An
    automated build without a user runs with --language-check log and these results: the texts without a tag of
    these sources get the tag und, and step language-check starts no agent. Result: the ids of the written
    results."""
    path = Path(out) / LANGUAGE_RESULT
    data = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {'sources': {}}
    written = []
    for entry in acquire.read_source_list(source_list):
        if not entry.get('language') and entry['id'] not in data['sources']:
            data['sources'][entry['id']] = dict(language=None, sure=False, by='code', reason=reason)
            written.append(entry['id'])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    return written


def language_inputs(out, source_list, item, entry):
    """The input of one source of step language-check: id, class, title, source (the source file), text (the
    DoclingDocument file or null) and rows (the row file or null)."""
    out = Path(out)
    return dict(id=item['id'], title=entry.get('title'), source=str(acquire.entry_path(source_list, entry)),
                text=str(out / item['docling']) if item.get('docling') else None,
                rows=str(out / item['rows']) if item.get('rows') else None, **{'class': item['class']})


def language_stop(out, source_list, mode):
    """Step language-check (module text, Language check). mode: wait, log or None. Result: (stop, record). stop is
    None when the step finishes, else the stop of the step; record is the record of the finished step."""
    results = read_language_results(out)
    sources = language_sources(out, source_list)
    without = [(item, entry) for item, entry in sources if not entry.get('language')]
    record = dict(mode=mode, languages={entry['id']: source_language(entry, {}) for _, entry in sources
                                        if entry.get('language')}, undetermined=[])
    if not without:
        return None, record

    def stop(**inputs):
        return {'step': LANGUAGE_STEP, 'description': 'Check the language of each source without a language in the '
                                                      'source list.',
                'inputs': dict(inputs, mode=mode, result=str(Path(out) / LANGUAGE_RESULT), out=str(out),
                               source_list=str(source_list), prompt=LANGUAGE_PROMPT)}

    if mode is None:
        return stop(question=LANGUAGE_QUESTION, modes=list(LANGUAGE_MODES),
                    sources=[item['id'] for item, _ in without]), record
    waiting = [language_inputs(out, source_list, item, entry) for item, entry in without
               if item['id'] not in results]
    if waiting:
        return stop(sources=waiting), record
    unsure = [item['id'] for item, entry in without if source_language(entry, results) is None]
    if unsure and mode == 'wait':
        return stop(unsure=[dict(language_inputs(out, source_list, item, entry), result=results[item['id']])
                            for item, entry in without if item['id'] in unsure]), record
    for _, entry in without:
        if source_language(entry, results) is not None:
            record['languages'][entry['id']] = source_language(entry, results)
    record['undetermined'] = unsure
    if unsure:
        record['warning'] = LANGUAGE_WARNING
    return None, record


def language_start_stop(out, source_list, mode, state):
    """The question of the mode at the start of the build (module text, Language check): the stop of step
    language-check before step init when the build has no mode, step init is not finished and an entry of the source
    list has no key language. Else None."""
    if mode is not None or 'init' in state['finished'] or not Path(source_list).is_file():
        return None
    without = [entry['id'] for entry in acquire.read_source_list(source_list) if not entry.get('language')]
    if not without:
        return None
    return {'step': LANGUAGE_STEP, 'description': 'Ask the user for the mode of the language check before the build.',
            'inputs': dict(question=LANGUAGE_QUESTION, modes=list(LANGUAGE_MODES), sources=without, mode=None,
                           result=str(Path(out) / LANGUAGE_RESULT), out=str(out), source_list=str(source_list),
                           prompt=LANGUAGE_PROMPT)}


def structured_entries(out):
    """The entries of class structured of OUT/manifest.json, or [] when the file does not exist (a build state
    without step extract)."""
    if not (Path(out) / 'manifest.json').is_file():
        return []
    return [item for item in extract.read_manifest(out)['files'] if item.get('class') == 'structured']


MAPPING_SET_SOURCES = {}  # {(path, source_sha256): result of kb/sssom.py is_mapping_set_file} (mapping_set_source)


def mapping_set_source(source, item):
    """True when the RDF file source of the manifest entry item holds a mapping set (kb/sssom.py
    is_mapping_set_file). The process reads each source edition once: the key is the path and the source_sha256 of
    the entry, else the path, the size and the modification time of the file."""
    path = Path(source)
    if not path.is_file():
        return False
    stat = path.stat()
    key = (str(path.resolve()), item.get('source_sha256') or (stat.st_size, stat.st_mtime_ns))
    if key not in MAPPING_SET_SOURCES:
        MAPPING_SET_SOURCES[key] = sssom.is_mapping_set_file(path)
    return MAPPING_SET_SOURCES[key]


def import_entries(out, source_list):
    """The structured sources of manifest.json that step import reads: a list of (manifest entry, source list entry,
    source path, schema). schema: sssom for an RDF source with a mapping set (kb/sssom.py is_mapping_set_file), rdf
    for another RDF source, else the schema of kb/table_import.py source_schema. A source with an error of the whole
    file of a step of FILE_ERROR_STEPS (kb/error_document.py failed_files) is no entry."""
    entries = {entry['id']: entry for entry in acquire.read_source_list(source_list)}
    failed = error_document.failed_files(out, FILE_ERROR_STEPS)
    chosen = []
    for item in structured_entries(out):
        if item['id'] not in entries or item['id'] in failed:
            continue
        source = acquire.entry_path(source_list, entries[item['id']])
        if extract.rdf_entry(item):
            schema = 'sssom' if mapping_set_source(source, item) else 'rdf'
        else:
            schema = table_import.source_schema(out, item, source)
        if schema is not None:
            chosen.append((item, entries[item['id']], source, schema))
    return chosen


def import_digest(item, schema, kb_folder, language=None):
    """The digest of the key imported of a structured source (module text, step import): the source_sha256 of the
    manifest entry, for a source with a row file " rows ROWS_SHA256", and for a source with a map file " map
    MAP_SHA256". Another row file of an equal source then gives a new import. A source with a language
    (source_language) adds " language TAG": a new language gives a new import."""
    digest = item.get('source_sha256')
    if item.get('rows_sha256'):
        digest = f"{digest} rows {item['rows_sha256']}"
    if schema == 'map' and table_import.map_path(kb_folder, item['id']).is_file():
        digest = f"{digest} map {table_import.map_digest(kb_folder, item['id'])}"
    return f'{digest} language {language}' if language else digest


def import_structured(db, source_list, out, domain, state=None):
    """Step import (module text). Add the section row of each structured source to import, then import it: an RDF
    source with kb/rdfimport.py write, a table source or a database source with kb/table_import.py import_source. A
    knowledge base of engineering-skills gets no import. state: the build state, or None for a state without
    imports. The key imported of state ({source id: import_digest}) names the imported files. The step imports a
    source when imported holds no equal digest for its id, or when the named step of the newest rerun is import
    (rerun_step). After each import the step sets the digest and writes the build state (with out). A failed import
    (a ValueError of kb/rdfimport.py write or of kb/table_import.py import_source) gives one line of the error
    document with record null, the key not_imported and no digest; the step continues with the next source. A source
    with an error of the whole file of a step of FILE_ERROR_STEPS gets the key not_imported and no new line.
    Result: {"files": [imported ids], "kept": [ids without a new import]}, with the keys rows, knowledge_bases and
    not_imported when they hold a value."""
    kb_folder = Path(db).parent
    write = state is not None
    state = state if state is not None else {}
    imported = state.setdefault('imported', {})
    again = rerun_step(state) == 'import'
    results = read_language_results(out)
    chosen = [(item, entry, source, schema, import_digest(item, schema, kb_folder, source_language(entry, results)))
              for item, entry, source, schema in import_entries(out, source_list)]
    bases = [item['id'] for item, _, _, schema, _ in chosen if schema == 'knowledge_base']
    todo = [work for work in chosen if work[3] != 'knowledge_base' and (again or imported.get(work[0]['id']) != work[4])]
    connection = ontology.open_db(db, 'load')
    try:
        with connection:
            for item, *_ in todo:
                row_write.write(connection, 'document_section', ('sec:' + item['id'], 'ed:' + item['id'],
                                                                 table_import.SECTION_LOCATOR), conflict='IGNORE')
    finally:
        connection.close()
    files, rows = [], {}
    # A source with an error of the whole file of a step of FILE_ERROR_STEPS gets no import and no new line
    # (import_entries).
    structured = {item['id'] for item in structured_entries(out)}
    not_imported = {source_id: reason for source_id, reason
                    in error_document.failed_files(out, FILE_ERROR_STEPS).items() if source_id in structured}
    agent_reasons = maps_open_work(out)
    for item, entry, source, schema, digest in todo:
        language = source_language(entry, results)
        try:
            if schema == 'rdf':
                error_document.clear(out, 'import', item['id'])
                result = json.loads(run_program(
                    'rdfimport.py', 'write', '--db', db, '--domain', domain, source, 'sec:' + item['id'],
                    *(['--url', entry['url']] if entry.get('url') else []),
                    *(['--language', language] if language else [])))
                left = result.get('left_open') or {}
                if left.get('meanings') or left.get('facts'):
                    error_document.append(out, 'import', item['id'], [('sec:' + item['id'], left['reason'] + ' '
                                                                       + ', '.join(left['facts'] + left['meanings']))])
            elif schema == 'sssom' and extract.rdf_entry(item):
                result = table_import.import_sssom_rdf(db, out, item, dict(entry, language=language) if language
                                                       else entry, source, domain)
                rows[item['id']] = dict(rows=result['rows'], failed=result['failed'])
            else:
                result = table_import.import_source(db, out, item, dict(entry, language=language) if language
                                                    else entry, kb_folder, domain, schema)
                rows[item['id']] = dict(rows=result['rows'], failed=result['failed'])
        except ValueError as error:
            reason = str(error)
            if item['id'] in agent_reasons:
                reason += f"; maps agent: {agent_reasons[item['id']]}"
            not_imported[item['id']] = reason
            error_document.append(out, 'import', item['id'], [(None, reason)])
            continue
        files.append(item['id'])
        imported[item['id']] = digest
        if write:
            write_state(out, state)
    names = {item['id'] for item, *_ in todo}
    record = {'files': files, 'kept': [item['id'] for item, _, _, schema, _ in chosen
                                       if item['id'] not in names and schema != 'knowledge_base']}
    for key, value in (('rows', rows), ('knowledge_bases', bases), ('not_imported', not_imported)):
        if value:
            record[key] = value
    return record


def map_sources(out, db, source_list):
    """The structured sources of manifest.json with the schema map (kb/table_import.py source_schema): a list of
    (manifest entry, map status)."""
    kb_folder = Path(db).parent
    return [(item, table_import.map_status(kb_folder, item)[0])
            for item, _, _, schema in import_entries(out, source_list) if schema == 'map']


def maps_open_work(out):
    """{source id: reason} of the key open_work of the marker file OUT/agent-done/maps.json of the maps agent: the
    sources that the agent cannot map (module text, Map review). {} without the marker file. ValueError for a marker
    file without the list open_work of entries {"id": ID, "reason": TEXT}."""
    marker = Path(out) / AGENT_DONE_DIR / f'{MAPS_STEP}.json'
    if not marker.is_file():
        return {}
    data = json.loads(marker.read_text(encoding='utf-8'))
    entries = data.get('open_work') if isinstance(data, dict) else None
    if not isinstance(entries, list) or not all(isinstance(entry, dict) and isinstance(entry.get('id'), str)
                                                and isinstance(entry.get('reason'), str) and entry['reason'].strip()
                                                for entry in entries):
        raise ValueError(f'{marker}: give a JSON object with the list open_work of entries {{"id": ID, "reason": '
                         'TEXT}')
    return {entry['id']: entry['reason'] for entry in entries}


def maps_stop(out, db, source_list, wait):
    """Step maps (module text). None when no source needs a map: no map status stops the import
    (kb/table_import.py map_blocks: a status other than proposed or reviewed; reviewed for a JSON source; reviewed
    when wait is true), or the marker file of the maps agent names the source in open_work (maps_open_work). Else the
    stop with the map input of each such source (kb/table_import.py map_input) and the marker file."""
    kb_folder = Path(db).parent
    given_up = maps_open_work(out)
    waiting = [table_import.map_input(out, item, kb_folder, status) for item, status in map_sources(out, db, source_list)
               if table_import.map_blocks(item, status, wait) and item['id'] not in given_up]
    if not waiting:
        return None
    return {'step': MAPS_STEP, 'description': 'Write the column map of each table source and database source with '
                                              'publisher columns (kb/table_import.py, map file).',
            'marker': str(Path(out) / AGENT_DONE_DIR / f'{MAPS_STEP}.json'),
            'inputs': {'maps': waiting, 'wait_for_reviewed_maps': wait, 'db': str(db), 'out': str(out),
                       'prompt': MAPS_PROMPT}}


def database_gaps(out):
    """The record of step extract (module text): the key database_gaps of each entry of OUT/manifest.json that holds
    a truncated table or a table without a row key (kb/extract.py database_rows). Result: {ID: GAPS}."""
    return {entry['id']: entry['database_gaps'] for entry in extract.read_manifest(out)['files']
            if any((entry.get('database_gaps') or {}).get(key) for key in ('truncated_tables',
                                                                           'tables_without_row_key'))}


def run_step(step, db, source_list, out, domain, domain_label=None, short_pdf_pages=extract.SHORT_PDF_PAGES,
             extractions=None, state=None):
    """Run one code step. Returns a small record of what it did. extractions: the folder of the Docling
    extractions (--extractions), or None. state: the build state, or None. Steps pdf-stitch, pdf-assemble and
    import read it (pdf_work, import_structured); step import writes the key imported into it."""
    if step == 'init':
        if not Path(db).exists():
            ontology.open_db(db, 'init').close()
            return {'created': True}
        return {'created': False}
    if step == 'extract':
        folder = ['--extractions', extractions] if extractions is not None else []
        run_program('extract.py', 'extract', '--source-list', source_list, '--out', out, *folder)
        manifest = extract.read_manifest(out)
        record = {'database_gaps': database_gaps(out), 'extracted': manifest.get('extracted', []),
                  'kept': manifest.get('kept', [])}
        report = extract.report_lines(manifest)
        return dict(record, report=report) if report else record
    elif step == 'plan':
        return json.loads(run_program('extract.py', 'plan', '--out', out, '--short-pdf-pages', short_pdf_pages))
    elif step == 'pdf-stitch':
        return {source_id: {key: len(value) for key, value in extract.stitch(out, source_id).items()
                            if key in ('outputs', 'overlaps', 'failed_pages')}
                for source_id in pdf_work(out, state)[0]}
    elif step == 'pdf-assemble':
        ids, entries = pdf_work(out, state)
        gaps = {}
        for source_id, entry in entries.items():
            difference = extract.state_difference(out, entry) if source_id in ids else None
            gaps[source_id] = (dict(other_file=difference) if difference else entry.get('pdf_gaps')
                               if source_id not in ids else extract.assemble(out, source_id, source_list, extractions))
        log_pdf_gaps(out, gaps)
        return gaps
    elif step == 'seed':
        label = ['--domain-label', domain_label] if domain_label else []
        run_program('load_sources.py', '--source-list', source_list, '--out', out, '--db', db, '--domain', domain,
                    *label, step)
    elif step in ('spans', 'load'):
        return json.loads(run_program('load_sources.py', '--source-list', source_list, '--out', out, '--db', db, step))
    elif step == 'verify-extraction':
        return verify_extractions(db, out, source_list)
    elif step == 'import':
        return import_structured(db, source_list, out, domain, state)
    elif step == 'clear-derived':
        return clear_derived_facts(db)
    elif step == 'load-owl2rl':
        return load_reasoning_rules(db)
    elif step == 'reason':
        return run_reasoner(db)
    return {}


def write_owl2rl_statements(connection):
    """Write the statement records of kb/owl2rl.py source_seed with the IDs of kb/relational.py build: the document,
    the edition, the section and the statement of each OWL 2 RL rule table. A row with an existing key stays. Result:
    the count of written rows. The caller holds the transaction."""
    written = 0
    for record in owl2rl.source_seed()['evidence']:
        document = identity('doc', record['issuer'], record['title'])
        edition = identity('ed', document, record['revision'])
        section = identity('sec', edition, record['locator'])
        for table, values in (
                ('source_document', (document, record['issuer'], record['title'])),
                ('document_edition', (edition, document, record['revision'], record['type'], record['url'])),
                ('document_section', (section, edition, record['locator'])),
                ('source_statement', (record['id'], section, record['statement_kind'], record['claim'],
                                      record['scope'], record['limits'], record['status'], record['acquisition'],
                                      record.get('behavior')))):
            written += row_write.write(connection, table, values, conflict='IGNORE').rowcount
    return written


def load_reasoning_rules(db):
    """Step load-owl2rl (module text, Reasoning steps). Result: dict(as_of, rules, added, statements)."""
    as_of = table_import.stated_as_of(db)
    with closing(ontology.open_db(db, 'load')) as connection:
        with connection:
            statements = write_owl2rl_statements(connection)
        result = ontology.load_owl2rl(connection, as_of)
    return dict(as_of=as_of, rules=result['rules'], added=result['added'], statements=statements)


def clear_derived_facts(db):
    """Step clear-derived (module text, Reasoning steps). Result: the count of deleted rows of each table of
    kb/reasoning.py clear_derived."""
    tables = ('kb_fact_premise', 'kb_fact_trace', 'kb_reasoning_run')
    with closing(ontology.open_db(db, 'load')) as connection:
        before = {table: connection.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in tables}
        before['kb_fact'] = connection.execute("SELECT count(*) FROM kb_fact WHERE origin='derived'").fetchone()[0]
        with connection:
            reasoning.clear_derived(connection)
    return before


def run_reasoner(db):
    """Step reason (module text, Reasoning steps). Result: the run summary of kb/reasoning.py reason."""
    as_of = table_import.stated_as_of(db)
    with closing(ontology.open_db(db, 'load')) as connection:
        return reasoning.reason(connection, as_of, leave_out_unstratified=True)


def rdf_text(out, source_id, source, base=None):
    """The RDF/XML text file of one structured source (module text, Step verify-extraction): the source file when
    read_store reads it as RDF/XML, else the copy OUT/terms-input/ID.DIGEST.rdf. DIGEST is the start of the SHA-256 of
    the source file, so a changed source file gets a new copy. The function writes the copy only when it does not exist,
    and then removes the earlier copies of the ID. base is the base IRI of the import (rdfimport.source_base). A file with a
    relative IRI gets it, so the copy names the entities of the import, and DIGEST then covers the base too. Result: (format of the source file, text file). ValueError when
    read_store cannot read the source file."""
    graph, fmt = rdfimport.read_store(source, lines=False)
    try:
        if fmt == 'xml':
            return fmt, Path(source)
        folder = Path(out) / TERMS_INPUT_DIR
        folder.mkdir(parents=True, exist_ok=True)
        digest = acquire.sha256_file(source)
        if base and not isinstance(graph, rdfimport.TripleStore) and any(str(node).startswith('file:///') for triple in graph for node in triple
                        if isinstance(node, rdfimport.URIRef)):
            graph = rdfimport.read_store(source, base, lines=False)[0]
            digest = hashlib.sha256(f'{digest} {base}'.encode()).hexdigest()
        text = folder / f'{source_id}.{digest[:16]}.rdf'
        if not text.exists():
            if isinstance(graph, rdfimport.TripleStore):
                rdfimport.write_rdfxml(graph, text)
            else:
                partial = text.with_name(text.name + '.partial')
                partial.write_text(graph.serialize(format='xml'), encoding='utf-8')
                partial.replace(text)
            earlier = re.compile(re.escape(source_id) + r'(\.[0-9a-f]{16})?\.rdf')
            for path in folder.iterdir():
                if path != text and earlier.fullmatch(path.name):
                    path.unlink()
        return fmt, text
    finally:
        if isinstance(graph, rdfimport.TripleStore):
            graph.close()


def verify_extractions(db, out, source_list, on=None):
    """Step verify-extraction (module text). on: the date of extracted_on and verified_on, else the date of today.
    Result: dict(editions, without_text), with the key failed_files ({edition: reason}) when it holds a value. An
    edition of a source with an error of the whole file of step extract or load (kb/error_document.py failed_files) gets no
    check. The step first removes its lines of the error document and appends one line of an error of the whole file
    (record null) for each edition with an error. The step then finishes: a later step leaves the source out
    (FILE_ERROR_STEPS)."""
    on = on or date.today().isoformat()
    version = 'sha256 ' + acquire.sha256_file(KB / 'passages.py')
    entries = {entry['id']: entry for entry in acquire.read_source_list(source_list)}
    error_document.clear(out, 'verify-extraction')
    failed_files = error_document.failed_files(out, FILE_ERROR_STEPS)
    editions, without_text, skipped = {}, [], {}
    with closing(ontology.open_db(db, 'load')) as connection:
        for entry in json.loads((Path(out) / 'manifest.json').read_text(encoding='utf-8'))['files']:
            edition = 'ed:' + entry['id']
            if entry['id'] in failed_files:
                skipped[edition] = failed_files[entry['id']]
                continue
            if not entry.get('docling') and not extract.rdf_entry(entry):
                without_text.append(dict(edition_id=edition, file=entry['file'], **{'class': entry['class']},
                                         reason=ROW_FILE_REASON if extract.row_entry(entry) else
                                         f"class {entry['class']}: kb/passages.py has no cut of a file of this "
                                         'class for kb/ontology.py verify_extraction'))
                continue
            try:
                if entry.get('docling'):
                    path, fmt, arguments = Path(out) / entry['docling'], 'docling', DOCLING_CUT
                    digest = acquire.sha256_file(path)
                    if digest != entry.get('docling_sha256'):
                        raise ValueError(f"{path}: SHA-256 {digest} differs from manifest.json "
                                         f"{entry.get('docling_sha256')}")
                else:
                    if entry['id'] not in entries:
                        raise ValueError(f"no entry {entry['id']} in the source list {source_list}")
                    source = acquire.entry_path(source_list, entries[entry['id']])
                    try:
                        base = rdfimport.source_base(connection, source, 'sec:' + entry['id'], entries[entry['id']].get('url'))
                        path = rdf_text(out, entry['id'], source, base)[1]
                    except ValueError as error:
                        raise ValueError(f'kb/rdfimport.py read_store cannot read the source file: {error}') from None
                    fmt, arguments = 'rdf', RDF_CUT
                    digest = acquire.sha256_file(path)
                if not connection.execute('SELECT 1 FROM document_edition WHERE edition_id=?', (edition,)).fetchone():
                    raise ValueError(f'no document_edition {edition}: run step load first')
                key = (edition, 'kb/passages.py', arguments)
                stored = connection.execute('SELECT text_sha256 FROM src_extraction_record WHERE edition_id=? AND tool=? '
                                            'AND arguments=?', key).fetchone()
                earlier = stored[0] if stored and fmt == 'rdf' and stored[0] != digest else None
                with connection:
                    if earlier:
                        row_write.write(connection, 'src_extraction_record', params=key,
                                        where='edition_id=? AND tool=? AND arguments=?',
                                        changes=dict(tool_version=version, text_sha256=digest, extracted_on=on,
                                                     span_count=None, verified_on=None))
                    else:
                        ontology.load(connection, {'extractions': [dict(
                            edition_id=edition, tool='kb/passages.py', tool_version=version, arguments=arguments,
                            heading=None, text_sha256=digest, extracted_on=on)]})
                    result = ontology.verify_extraction(connection, path, fmt, edition, on)
                editions[edition] = dict(verified=result['verified'], **(dict(earlier_text_sha256=earlier) if earlier else {}))
            except (OSError, ValueError, sqlite3.Error) as error:
                editions[edition] = dict(error=str(error))
                error_document.append(out, 'verify-extraction', entry['id'], [(None, f'{edition}: {error}')])
    result = dict(editions=editions, without_text=without_text)
    if skipped:
        result['failed_files'] = skipped
    return result


def log_pdf_gaps(out, gaps):
    """Step pdf-assemble: remove the lines of the step from the error document, then append one line per gap of each
    PDF (gaps: {id: pdf_gaps}): a failed page (record "page N"), a point that the agent did not find (record "page
    N") and an unresolved overlap (record "pages A-B"). Result: the count of lines."""
    error_document.clear(out, 'pdf-assemble')
    count = 0
    for source_id, value in gaps.items():
        value = value or {}
        failures = [(f"page {page['page']}", 'failed page: ' + json.dumps(page.get('defects'), ensure_ascii=False))
                    for page in value.get('failed_pages') or []]
        failures += [(f"page {point.get('page')}", 'point not found: ' + json.dumps(point, ensure_ascii=False))
                     for point in value.get('not_found') or []]
        failures += [(f"pages {min(overlap['pages'])}-{max(overlap['pages'])}" if overlap.get('pages') else 'pages',
                      f"unresolved overlap of the outputs {overlap.get('before')} and {overlap.get('after')}")
                     for overlap in value.get('unresolved_overlaps') or []]
        failures += [(f"page {item['page']}", 'the recovery gave an item for a page that is no gap; the document keeps the '
                      'accepted text of the page, without this item: ' + json.dumps(item, ensure_ascii=False))
                     for item in value.get('outside_gap') or []]
        failures += [(f"pages {', '.join(map(str, item['pages']))}", 'an item covers a page that the recovery gives and a '
                      'page with an accepted text; the document keeps both, so a text of these pages can occur two times: '
                      + json.dumps(item, ensure_ascii=False)) for item in value.get('shared_pages') or []]
        failures += [('page texts', value[key]) for key in ('unknown_file', 'other_file') if value.get(key)]
        count += error_document.append(out, 'pdf-assemble', source_id, failures)
    return count


def term_documents(out, source_list, db):
    """The documents of step terms: one entry for each file of manifest.json (module text, Term documents), with the
    keys term_run and recognition from the views document_without_term_run and document_without_recognition, and the
    key language (source_language, else und). A structured source has no text: step terms skips it. A file with an
    error of the whole file of a step of FILE_ERROR_STEPS (kb/error_document.py failed_files) has no text and the
    reason of that error."""
    out = Path(out)
    entries = {entry['id']: entry for entry in acquire.read_source_list(source_list)}
    results = read_language_results(out)
    failed = error_document.failed_files(out, FILE_ERROR_STEPS)
    documents = []
    with closing(ontology.open_db(db, 'load')) as connection:
        without_run = {d for d, in connection.execute('SELECT document_id FROM document_without_term_run')}
        without_recognition = {d for d, in connection.execute('SELECT document_id FROM document_without_recognition')}
        for item in json.loads((out / 'manifest.json').read_text(encoding='utf-8'))['files']:
            source = acquire.entry_path(source_list, entries[item['id']]) if item['id'] in entries else None
            document_id = 'doc:' + item['id']
            document = dict(id=item['id'], document_id=document_id, edition_id='ed:' + item['id'],
                            source=str(source) if source else None, text=None, format=None, map=None, reason=None,
                            language=(source_language(entries[item['id']], results) if item['id'] in entries
                                      else None) or ontology.UNDETERMINED,
                            term_run=document_id not in without_run,
                            recognition=document_id not in without_recognition, **{'class': item['class']})
            if item.get('docling') and item['id'] in failed:
                document['reason'] = 'error document: ' + failed[item['id']]
            elif item.get('docling'):
                document.update(text=str(out / item['docling']), format='docling',
                                map=str(out / 'spans' / 'maps' / f"{item['id']}.json"))
            elif item['class'] == 'structured':
                document['reason'] = IMPORT_REASON
            else:
                document['reason'] = f"class {item['class']}: kb/passages.py has no cut of this file"
            documents.append(document)
    return documents


def pdf_stop(out, short_pdf_pages, max_agents):
    """The pdf agent step. First check each output file that exists for an open window and record the result. Then
    cut the window file of each open window that has none (open_windows) and describe the open windows. None when no
    window is open."""
    for window in extract.next_windows(out, short_pdf_pages):
        if Path(window['output']).is_file():
            extract.record_result(window, extract.check_output(window))
    windows = extract.open_windows(out, short_pdf_pages)
    if not windows:
        return None
    return {'step': 'pdf', 'description': 'Extraction of the PDF windows by agents (kb/EXTRACT.md).',
            'inputs': {'windows': windows, 'max_ocr_agents': max_agents, 'prompt': extract.PDF_PROMPT}}


def recovery_stop(out):
    """The pdf-recovery agent step. For each PDF that needs a recovery: check its recovery output once when the file
    exists and the check is not recorded. Then describe the PDFs whose recovery output does not exist, with the
    window files around each gap and the copies of the outputs on both sides (open_recovery). None when no PDF
    waits."""
    waiting = []
    for source_id in extract.pdf_ids(out):
        needed = extract.recovery_input(out, source_id)
        if needed is None or extract.recovery_state(out, source_id) is not None:
            continue
        if Path(needed['output']).is_file():
            extract.check_recovery(out, source_id)
        else:
            waiting.append(extract.open_recovery(out, source_id))
    if not waiting:
        return None
    return {'step': 'pdf-recovery', 'description': 'Recovery of the failed pages and overlaps of a PDF by one agent '
                                                   'per PDF (kb/EXTRACT.md).',
            'inputs': {'recoveries': waiting, 'prompt': extract.RECOVERY_PROMPT}}


def agent_stop(out, step, db, source_list, max_agents, domain):
    """The stop of the agent step step (terms, meanings, facts or checks; review_step stops the step
    decision-review): the description, the marker file and the inputs, with the prompt file of the step
    (AGENT_PROMPTS)."""
    marker = Path(out) / AGENT_DONE_DIR / f'{step}.json'
    return {'step': step, 'description': AGENT_STEPS[step], 'marker': str(marker),
            'inputs': {'skill': SKILL, 'db': str(db), 'source_list': str(source_list), 'out': str(out),
                       'max_ocr_agents': max_agents, 'domain': domain, 'prompt': AGENT_PROMPTS[step]}}


def link_inputs(out, db, source_list):
    """The inputs of step link (module text, Step link): imported (id, section and schema of each structured source
    of manifest.json) and candidates (the file OUT/work/link/candidates.json of kb/table_import.py link_candidates,
    and the count)."""
    imported = [dict(id=item['id'], section='sec:' + item['id'], schema=schema)
                for item, _, _, schema in import_entries(out, source_list)]
    candidates = table_import.link_candidates(db, [entry['section'] for entry in imported
                                                   if entry['schema'] != 'knowledge_base'])
    path = Path(out) / LINK_DIR / 'candidates.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(paths.dumps(dict(candidates=candidates), indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    return dict(imported=imported, candidates=dict(file=str(path), count=len(candidates)))


def structured_items(connection, out):
    """The records of the structured sources of OUT/manifest.json only (module text, Structured sources): the
    document IDs, the passages of the sections sec:ID, the meanings and the facts that cite these passages, and each
    entity whose meanings and subject facts all cite these passages. Result: a set of IDs."""
    ids = [item['id'] for item in structured_entries(out)]
    if not ids:
        return set()
    connection.execute('CREATE TEMP TABLE IF NOT EXISTS build_structured_passage(passage_id TEXT PRIMARY KEY)')
    connection.execute('DELETE FROM build_structured_passage')
    marks = ','.join('?' * len(ids))
    connection.execute(f'INSERT INTO build_structured_passage SELECT passage_id FROM src_source_passage '
                       f'WHERE section_id IN ({marks})', ['sec:' + i for i in ids])
    items = {'doc:' + i for i in ids}
    items |= {p for p, in connection.execute('SELECT passage_id FROM build_structured_passage')}
    items |= {m for m, in connection.execute('SELECT meaning_id FROM kb_meaning WHERE passage_id IN '
                                             '(SELECT passage_id FROM build_structured_passage)')}
    items |= {f for f, in connection.execute('SELECT fact_id FROM kb_fact WHERE passage_id IN '
                                             '(SELECT passage_id FROM build_structured_passage)')}
    items |= {e for e, in connection.execute(
        'SELECT entity_id FROM kb_entity e WHERE (EXISTS(SELECT 1 FROM kb_meaning m WHERE m.entity_id=e.entity_id) '
        'OR EXISTS(SELECT 1 FROM kb_fact f WHERE f.subject=e.entity_id AND f.origin=\'asserted\')) '
        'AND NOT EXISTS(SELECT 1 FROM kb_meaning m WHERE m.entity_id=e.entity_id AND (m.passage_id IS NULL OR '
        'm.passage_id NOT IN (SELECT passage_id FROM build_structured_passage))) '
        'AND NOT EXISTS(SELECT 1 FROM kb_fact f WHERE f.subject=e.entity_id AND f.origin=\'asserted\' AND '
        'f.passage_id NOT IN (SELECT passage_id FROM build_structured_passage))')}
    return items


def check_rules(db):
    """The triage rules of the checks on the database file db (triage.read_rule_set): the rules of the file
    triage_rules.json in the folder of db, when this file exists, then the rules of kb/triage_rules.json
    (triage.RULES_FILE). The code runs the generic rules on the fixture triage_fixture.json in the folder of db
    (triage.read_fixture, triage.fixture_samples): each generic rule with a fixture entry gets the sample of the
    fixture. A generic rule that decides a term of the fixture gets a sample with terms 1 or more."""
    return triage.read_rule_set(db)['rules']


def check_lists(db, step, out=None):
    """Run the check lists of the agent step step (STEP_CHECKS) on the database file db, read-only.

    out: the output folder of the build, or None. With out, the lists of a step of SKIPS_STRUCTURED leave out each
    row whose first cell is an ID of structured_items (module text, Structured sources).

    Result: dict(as_of, lists): lists maps 'COMMAND.LIST' to the rows of the list. The as-of date: the key as_of of
    the checks.json of the KB folder. Without this key as_of is None, each record counts, and the result also holds note
    and dated (kb/ontology.py undated_fields: the records with a start or an end date). structure reads the keys declaration and upper of the same checks.
    closure reads the triage rules of check_rules."""
    kb_file = passages.kb_checks(db)
    as_of = table_import.stated_as_of(db)
    path, checks = passages.read_checks(kb_file)
    values = {name: passages.checks_option(path, checks, name) if checks is not None else passages.OPTION_DEFAULTS[name]
              for name in ('declaration', 'upper')}
    commands = {
        'closure': lambda connection: ontology.closure(connection, check_rules(db)),
        'coverage': ontology.coverage,
        'structure': lambda connection: ontology.structure(connection, values['declaration'], values['upper']),
    }
    lists = {}
    with closing(ontology.open_db(db, 'read')) as connection:
        ontology.use_as_of(connection, as_of)
        skip = structured_items(connection, out) if out is not None and step in SKIPS_STRUCTURED else set()
        for command, names in STEP_CHECKS[step].items():
            result = commands[command](connection)
            for name, value in result.items():
                if name in ('review', 'dated') or not (isinstance(value, dict) and 'items' in value):
                    continue
                if names is None or name in names:
                    lists[f'{command}.{name}'] = [row for row in value['items'] if not (
                        skip and isinstance(row, (list, tuple)) and row and str(row[0]) in skip)]
        undated = ontology.undated_fields(connection)
    return dict(as_of=as_of, **undated, lists=lists)


def item_key(name, row):
    """The key of a row of the list name: the first ITEM_WIDTH cells as strings. A row that is not a list: the row."""
    if not isinstance(row, (list, tuple)):
        return row
    return [str(cell) for cell in row[:ITEM_WIDTH.get(name, 1)]]


def entry_key(entry, name):
    """The item of an open_work entry in the form of item_key for the list name: a string gives a list of one string.
    A list with more cells than ITEM_WIDTH (for example the full row) gives its first ITEM_WIDTH cells."""
    item = entry.get('item')
    if isinstance(item, (list, tuple)):
        return [str(cell) for cell in item[:max(ITEM_WIDTH.get(name, 1), 1)]]
    return [str(item)] if item is not None else None


def entry_complete(entry, name=None):
    """True when the open_work entry names the reason (non-empty string) or the passages read (non-empty list). For
    the list name of a structure item (STRUCTURE_ITEM_LISTS) and for ambiguous_occurrence, True only when the entry names
    the passages read (a non-empty list), as the files checks.md and meanings.md of skills/knowledge-curation/agents require."""
    reason, read = entry.get('reason'), entry.get('passages')
    passages_read = isinstance(read, list) and bool(read)
    if name in STRUCTURE_ITEM_LISTS or name == 'ambiguous_occurrence':
        return passages_read
    return (isinstance(reason, str) and bool(reason.strip())) or passages_read


def remaining_items(checked, marker):
    """The rows of the check lists that no complete open_work entry of the marker covers (module text). Result: dict
    'COMMAND.LIST' -> rows, only lists with rows. A marker that is no JSON object, or open_work that is no list, covers
    no row."""
    entries = marker.get('open_work') if isinstance(marker, dict) else None
    entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    out = {}
    for qualified, rows in checked['lists'].items():
        command, name = qualified.split('.', 1)
        keys = [entry_key(e, name) for e in entries
                if e.get('check') in (command, name, qualified) and entry_complete(e, name)]
        left = [row for row in rows if item_key(name, row) not in keys]
        if left:
            out[qualified] = left
    return out


def check_agent_step(out, step, db, attempt):
    """Check the agent step step after its marker file: run check_lists and compare with the open_work entries.

    Writes OUT/agent-checks/STEP.ATTEMPT.json with the as-of date, the marker file, the rows of each list, the
    remaining rows (key remaining) and the item key of each remaining row (key remaining_items). The marker file stays.
    Result: dict(accepted, file, counts, remaining_counts, marker)."""
    marker_file = Path(out) / AGENT_DONE_DIR / f'{step}.json'
    try:
        marker = json.loads(marker_file.read_text(encoding='utf-8'))
    except ValueError:
        marker = None
    checked = check_lists(db, step, out)
    remaining = remaining_items(checked, marker)
    return write_check_result(out, step, attempt, checked, remaining, str(marker_file))


def write_check_result(out, step, attempt, checked, remaining, marker):
    """Write OUT/agent-checks/STEP.ATTEMPT.json with the result of the check of an agent step: checked (check_lists),
    remaining (remaining_items) and marker (the path of the marker file, or None). Result: dict(accepted, file,
    marker, attempt, counts, remaining_counts)."""
    accepted = not remaining
    folder = Path(out) / CHECKS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    result_file = folder / f'{step}.{attempt}.json'
    result_file.write_text(paths.dumps(dict(step=step, attempt=attempt, as_of=checked['as_of'],
                                           **{key: checked[key] for key in ('note', 'dated') if key in checked},
                                           marker=marker, accepted=accepted, lists=checked['lists'],
                                           remaining=remaining,
                                           remaining_items={qualified: [item_key(qualified.split('.', 1)[1], row)
                                                                        for row in rows]
                                                            for qualified, rows in remaining.items()}),
                                      indent=1, ensure_ascii=False) + '\n',
                           encoding='utf-8')
    return dict(accepted=accepted, file=str(result_file), marker=marker, attempt=attempt,
                counts={name: len(rows) for name, rows in checked['lists'].items()},
                remaining_counts={name: len(rows) for name, rows in remaining.items()})


def review_texts(out, source_list=None):
    """The text file of each document of OUT/manifest.json that has one: the DoclingDocument file. Step
    decision-review skips the structured sources (module text, Structured sources). source_list: unused; the
    parameter stays for the callers. Result: document ID to (path, format)."""
    out = Path(out)
    texts = {}
    for item in json.loads((out / 'manifest.json').read_text(encoding='utf-8'))['files']:
        if item.get('docling') and (out / item['docling']).is_file():
            texts['doc:' + item['id']] = (out / item['docling'], 'docling')
    return texts


def step_commands():
    """The keys of the inputs of each agent step that say how to run a kb command. command: the text before the relative
    path of a command, for example `uv run python -B` before `kb/ontology.py`, which runs in the folder runtime. In a
    project with a runtime binding, command names the project helper run.py, and the command runs in any folder. runtime:
    the package folder, in which the paths skill and prompt start. With a binding it is relative to the project folder:
    a state file holds no absolute path below the package folder (kb/paths.py)."""
    binding = os.environ.get('ENGINEERING_SKILLS_BINDING')
    if not binding:
        return dict(command='uv run python -B', runtime=str(paths.ROOT))
    helper = Path(binding).absolute().with_name('run.py')
    project = helper.parent.parent
    return dict(command=f'uv run python -B {shlex.quote(str(helper))}',
                runtime=os.path.relpath(paths.ROOT.resolve(), project.resolve()))


def form_words(text):
    """The words of a text for the search of a written form: a list of (word, start, end). The comparison ignores the case
    and diacritics (kb/discovery.py _folded). A word is a run of letters and digits of any script. Each character of a
    script without word spaces is a word (kb/catalog_ranking.py UNSPACED). start and end are positions in text."""
    folded, positions = discovery._folded(text)
    return [(match.group(), positions[match.start()], positions[match.end() - 1] + 1) for match in WORD.finditer(folded)]


def form_locations(texts, wanted, limit=LOCATION_LIMIT, span_limit=SPAN_KEY_LIMIT, characters=None):
    """The text files that hold each written form of wanted (a list of (document_id, written_form)): for each item,
    in the same order, dict(documents_total, sources), or None when the document has no text file. sources: a list of
    dict(document_id, file, format, occurrences, spans_total, span_keys). A word sequence of the text equal to the word
    sequence of the form (form_words) is a match. A form without a letter and a digit, for example `±`, matches as a part
    of the text. A document ID '' searches every text file. sources holds at most limit files and span_keys at most
    span_limit keys; 0 gives all. documents_total, occurrences and spans_total count each hit.
    characters: a count, or None. With a count, each source gets the key texts: for each occurrence of the listed spans,
    dict(span_key, text) with this count of characters of the span on each side."""
    need, literal = {}, {}
    for document_id, written_form in wanted:
        words = tuple(word for word, *_ in form_words(written_form))
        if words:
            need.setdefault(words, set()).add(document_id)
        elif written_form.strip():
            literal.setdefault(written_form.strip(), set()).add(document_id)
    lengths = sorted({len(words) for words in need})
    hits = {}
    for document_id, (path, fmt) in sorted(texts.items()):
        text, items = passages.spans(path, fmt)
        items = sorted(items, key=lambda item: item['start'])
        starts = [item['start'] for item in items]

        def hit(key, first, last):
            position = bisect.bisect_right(starts, first) - 1
            item = items[position] if position >= 0 and first < items[position]['end'] else None
            entry = hits.setdefault((key, document_id), dict(occurrences=0, spans={}))
            entry['occurrences'] += 1
            if item is None:
                return
            found = entry['spans'].setdefault(item['key'], [])
            if characters is not None:
                low, high = max(item['start'], first - characters), min(item['end'], last + characters)
                found.append(' '.join(text[low:high].split()))

        def asked(owners):
            return owners and ('' in owners or document_id in owners)

        found = form_words(text)
        words = [word for word, *_ in found]
        for length in lengths:
            for index in range(len(words) - length + 1):
                key = tuple(words[index:index + length])
                if asked(need.get(key)):
                    hit(key, found[index][1], found[index + length - 1][2])
        for form, owners in literal.items():
            if asked(owners):
                for match in re.finditer(re.escape(form), text):
                    hit(form, match.start(), match.end())
    result = []
    for document_id, written_form in wanted:
        key = tuple(word for word, *_ in form_words(written_form)) or written_form.strip()
        if document_id and document_id not in texts:
            result.append(None)
            continue
        names = [name for name in ([document_id] if document_id else sorted(texts)) if (key, name) in hits]
        sources = []
        for name in names[:limit or None]:
            entry = hits[(key, name)]
            keys = list(entry['spans'])[:span_limit or None]
            sources.append(dict(document_id=name, file=str(texts[name][0]), format=texts[name][1],
                                occurrences=entry['occurrences'], spans_total=len(entry['spans']), span_keys=keys))
            if characters is not None:
                sources[-1]['texts'] = [dict(span_key=span, text=line) for span in keys for line in entry['spans'][span]]
        result.append(dict(documents_total=len(names), sources=sources))
    return result


def sources_without_text(out, texts):
    """The ids of the sources of OUT/manifest.json that have no text file in texts (review_texts)."""
    return [item['id'] for item in json.loads((Path(out) / 'manifest.json').read_text(encoding='utf-8'))['files']
            if 'doc:' + item['id'] not in texts]


def no_location_text(document_id, written_form, located, texts, without_text):
    """Why a written form has no location, in words: what the search read and what it did not read. None when located (one
    result of form_locations) holds a source."""
    if not written_form.strip():
        return 'The written form is empty, so the search looked for no text.'
    if located is None:
        return f'The document {document_id} has no text file in this build.'
    if located['documents_total']:
        return None
    if document_id:
        return f'{NO_LOCATION_REASON}. The search read the text file of {document_id}.'
    names = ', '.join(without_text[:100]) + (f' and {len(without_text) - 100} more in manifest.json'
                                             if len(without_text) > 100 else '')
    unread = (f' Sources without a text file, which the search did not read: {len(without_text)} ({names}).'
              if without_text else '')
    return f'{NO_LOCATION_REASON}. Text files that the search read: {len(texts)}.{unread}'


def no_text_reason(document_id, written_form, located, texts, without_text):
    """The reason of the open_work entry of a decision whose written form has no location: no_location_text and what stays
    open. None when the written form has a location."""
    text = no_location_text(document_id, written_form, located, texts, without_text)
    if text and located is None and written_form.strip():
        text = f'{NO_SOURCE_REASON}. {text}'
    return text and f'{text} The reason of the decision stays unchecked.'


def locations(out, form, document_id='', limit=LOCATION_LIMIT, span_limit=SPAN_KEY_LIMIT, characters=TEXT_CHARACTERS):
    """The command locations: the text files of the build folder out that hold the written form form (form_locations with
    the text of each occurrence). Result: dict(form, document_id, documents_total, sources, text)."""
    texts = review_texts(out)
    [found] = form_locations(texts, [(document_id, form)], limit, span_limit, characters)
    reason = no_location_text(document_id, form, found, texts, sources_without_text(out, texts))
    sources = found['sources'] if found else []
    total = found['documents_total'] if found else 0
    short = [entry for entry in sources if len(entry['span_keys']) < entry['spans_total']]
    text = reason or f'Text files with the written form: {total}. This reply lists {len(sources)}.' + (
        f' Listed files with more spans than their list: {len(short)}.' if short else '') + (
        ' The option --locations 0 gives each file and each span.' if short or len(sources) < total else '')
    return dict(form=form, document_id=document_id, documents_total=total, sources=sources, text=text)


def review_batches(out, db, attempt, rows, source_list=None, limits=(LOCATION_LIMIT, SPAN_KEY_LIMIT)):
    """Write the batch files of the attempt attempt of step decision-review for rows, the rows of the list
    closure.decision_without_review (key columns, decision, reason). Result: for each batch dict(input, output, count).
    source_list: the source list of the build (review_texts); the key sources of each decision comes from
    form_locations with limits (the counts of text files and of span keys).

    Each decision of a batch file holds candidate (method, occurrences, passage_id and noise of the
    tmp_build_term_candidate row with the same document_id, normalized and language, or null) and docling (the path of
    OUT/docling/ID.json for the document doc:ID when the file exists, or null). It also holds documents_total (the count
    of the text files with the written form), more (the command that gives the rest, when a list is shorter than its total)
    and reason_without_text (no_text_reason, when no text file holds the written form)."""
    folder = Path(out) / REVIEW_DIR / str(attempt)
    folder.mkdir(parents=True, exist_ok=True)
    fields = ('method', 'occurrences', 'passage_id', 'noise')
    with closing(ontology.open_db(db, 'read')) as connection:
        candidates = {tuple(row[:3]): dict(zip(fields, row[3:])) for row in connection.execute(
            'SELECT document_id,normalized,language,' + ','.join(fields) + ' FROM tmp_build_term_candidate')}
    decisions = []
    for document_id, normalized, language, written_form, decision, reason in rows:
        docling = Path(out) / 'docling' / f'{document_id[4:]}.json' if document_id.startswith('doc:') else None
        decisions.append(dict(document_id=document_id, normalized=normalized, language=language,
                              written_form=written_form, decision=decision, reason=reason,
                              candidate=candidates.get((document_id, normalized, language)),
                              docling=str(docling) if docling is not None and docling.is_file() else None))
    texts = review_texts(out, source_list)
    without_text = sources_without_text(out, texts)
    for decision, found in zip(decisions, form_locations(
            texts, [(d['document_id'], d['written_form']) for d in decisions], *limits)):
        decision.update(found or dict(documents_total=0, sources=None))
        reason = no_text_reason(decision['document_id'], decision['written_form'], found, texts, without_text)
        if reason:
            decision['reason_without_text'] = reason
        elif len(found['sources']) < found['documents_total'] or any(
                len(source['span_keys']) < source['spans_total'] for source in found['sources']):
            document = f" --document {shlex.quote(decision['document_id'])}" if decision['document_id'] else ''
            decision['more'] = (f"{step_commands()['command']} kb/build.py locations --out {shlex.quote(str(out))}{document} "
                                f"--form={shlex.quote(decision['written_form'])} --locations 0")
    batches = []
    for start in range(0, len(decisions), REVIEW_BATCH_SIZE):
        number = start // REVIEW_BATCH_SIZE + 1
        batch_file, output = folder / f'batch-{number}.json', folder / f'batch-{number}.out.json'
        part = decisions[start:start + REVIEW_BATCH_SIZE]
        batch_file.write_text(paths.dumps(dict(step=REVIEW_STEP, attempt=attempt, batch=number, output=str(output),
                                              decisions=part), indent=1, ensure_ascii=False) + '\n',
                              encoding='utf-8')
        batches.append(dict(input=str(batch_file), output=str(output), count=len(part)))
    return batches


def meaning_batches(out, db):
    """The command meaning-batches: write OUT/work/meanings/batches/batch-N.json for each occurrence of the list
    closure.ambiguous_occurrence, REVIEW_BATCH_SIZE occurrences in one file, in the order of the passages.

    A file holds passages (passage ID to locator and complete text of the span, text null when no span map of OUT/spans/maps
    names the passage), forms (form ID to written form, language and candidates: each current meaning of the form with its
    entity and its definition) and occurrences (occurrence_id, passage_id, form_id, start_offset, end_offset, method). The agent
    loads each occurrence with the fields of the file and a meaning_id, or with candidate_meaning_ids and review_reason.
    Result: dict(occurrences, passages_without_text, batches)."""
    out = Path(out)
    wanted = [row[0] for row in check_lists(db, 'meanings', out)['lists']['closure.ambiguous_occurrence']]
    with closing(ontology.open_db(db, 'read')) as connection:
        ontology.use_as_of(connection, table_import.stated_as_of(db))
        read = lambda sql, *key: connection.execute(sql, key).fetchall()
        rows = sorted((read('SELECT passage_id,start_offset,occurrence_id,form_id,end_offset,method FROM src_entity_occurrence '
                           'WHERE occurrence_id=?', key)[0] for key in wanted), key=lambda row: (row[0], row[1] or 0, row[2]))
        located = {row[0]: read('SELECT locator,section_id FROM src_source_passage WHERE passage_id=?', row[0])[0] for row in rows}
        forms = {}
        for form in sorted({row[3] for row in rows}):
            [(written, language)] = read('SELECT written_form,language FROM kb_lexical_form WHERE form_id=?', form)
            forms[form] = dict(written_form=written, language=language, candidates=[
                dict(zip(('meaning_id', 'entity_id', 'definition'), row)) for row in read(
                    'SELECT DISTINCT m.meaning_id,m.entity_id,m.definition FROM kb_meaning_form mf JOIN current_meaning m '
                    'USING(meaning_id) WHERE mf.form_id=? ORDER BY 1', form)])
    texts, span_text = review_texts(out), {}
    for source in sorted({section.removeprefix('sec:') for _, section in located.values()}):
        map_file = out / 'spans' / 'maps' / f'{source}.json'
        if 'doc:' + source not in texts or not map_file.is_file():
            continue
        text, items = passages.spans(*texts['doc:' + source])
        mapping = json.loads(map_file.read_text(encoding='utf-8'))
        for item in items:
            if passage := passages.passage_of(mapping, item):
                span_text[passage] = text[item['start']:item['end']]
    folder = out / 'work' / 'meanings' / 'batches'
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob('batch-*.json'):     # an earlier call listed occurrences that have a choice now
        old.unlink()
    batches = []
    for start in range(0, len(rows), REVIEW_BATCH_SIZE):
        part = rows[start:start + REVIEW_BATCH_SIZE]
        file = folder / f'batch-{len(batches) + 1}.json'
        file.write_text(paths.dumps(dict(
            passages={key: dict(locator=located[key][0], text=span_text.get(key)) for key in dict.fromkeys(row[0] for row in part)},
            forms={key: forms[key] for key in sorted({row[3] for row in part})},
            occurrences=[dict(occurrence_id=o, passage_id=p, form_id=f, start_offset=s, end_offset=e, method=m)
                         for p, s, o, f, e, m in part]), indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
        batches.append(dict(file=str(file), count=len(part)))
    return dict(occurrences=len(rows), passages_without_text=sorted(set(located) - set(span_text)), batches=batches)


def meaning_batches_main(argv):
    """The command meaning-batches."""
    parser = argparse.ArgumentParser(prog='build.py meaning-batches', description='Write each ambiguous occurrence that no agent '
                                     'read with the text of its passage and the definitions of its meanings.')
    parser.add_argument('--db', type=Path, required=True, metavar='FILE')
    parser.add_argument('--out', type=Path, required=True, metavar='DIR')
    args = parser.parse_args(argv)
    try:
        result = meaning_batches(args.out.absolute(), args.db.absolute())
    except (OSError, ValueError, KeyError) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(paths.dumps(result, indent=1, ensure_ascii=False))
    return 0


def write_unsourced_outputs(batches):
    """Write the output file of each batch of batches without output file whose decisions all have docling null and
    no sources. The file holds no review row and one open_work entry per decision: check decision_without_review, item
    (the 4 key values), the reason reason_without_text of the decision and passages []. A batch file of an earlier
    version has no such reason: the entry then gets NO_LOCATION_REASON (sources empty) or NO_SOURCE_REASON (sources
    null). Result: the batches with a new output file."""
    written = []
    for batch in batches:
        output = paths.local(batch['output'])
        if output.is_file():
            continue
        decisions = json.loads(paths.local(batch['input']).read_text(encoding='utf-8'))['decisions']
        if not decisions or any(d['docling'] is not None or d.get('sources') for d in decisions):
            continue
        entries = [dict(check='decision_without_review',
                        item=[d['document_id'], d['normalized'], d['language'], d['written_form']],
                        reason=d.get('reason_without_text') or (
                            NO_LOCATION_REASON if d.get('sources') == [] else NO_SOURCE_REASON), passages=[])
                   for d in decisions]
        output.write_text(paths.dumps(dict(decision_reviews=[], open_work=entries), indent=1, ensure_ascii=False)
                          + '\n', encoding='utf-8')
        written.append(batch)
    return written


def output_open_work(path):
    """The open_work entries of the output file of a reader of step decision-review. A file that does not exist, that
    is no JSON object or whose open_work is no list gives no entry."""
    try:
        data = json.loads(paths.local(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    entries = data.get('open_work') if isinstance(data, dict) else None
    return entries if isinstance(entries, list) else []


def review_step(out, db, attempts, source_list=None, limits=(LOCATION_LIMIT, SPAN_KEY_LIMIT)):
    """Step decision-review. attempts: the list of the earlier results of the step (build-state.json step_checks).

    The readers run once: only the first check writes batches. Code writes the output file of each batch whose
    decisions all have docling null (write_unsourced_outputs). While a batch of
    the last attempt has no output file: the batches without output file. Else run the check of the step with the
    open_work entries of the output files of all attempts and append the result to attempts. Result None when the
    step ends: the check accepts the step, or the readers of the batches ran (the caller then records the remaining
    decisions of the last result as open work). Else the batches of the first attempt (review_batches) with the
    remaining decisions without the batches that write_unsourced_outputs gave an output file."""
    if attempts and attempts[-1].get('batches'):
        write_unsourced_outputs(attempts[-1]['batches'])
        pending = [batch for batch in attempts[-1]['batches'] if not paths.local(batch['output']).is_file()]
        if pending:
            return pending
    entries = [entry for earlier in attempts for batch in earlier.get('batches', [])
               for entry in output_open_work(batch['output'])]
    attempt = len(attempts) + 1
    checked = check_lists(db, REVIEW_STEP, out)
    remaining = remaining_items(checked, {'open_work': entries})
    result = write_check_result(out, REVIEW_STEP, attempt, checked, remaining, None)
    if remaining and not attempts:
        result['batches'] = review_batches(out, db, attempt, remaining['closure.decision_without_review'],
                                           source_list, limits)
        attempts.append(result)
        return review_step(out, db, attempts, source_list, limits)
    attempts.append(result)
    return result.get('batches')


def record_open_work(state, step, result):
    """Write one open_work entry of OUT/build-state.json for each remaining item of the check result result of the
    agent step step (check_agent_step or review_step), after the replacement of the earlier entries of the step. An
    entry holds step, check (COMMAND.LIST), item (the item key, as in the key remaining_items of the result file),
    row (the row of the list), file (the result file), reason (OPEN_WORK_REASON) and passages (an empty list: no
    agent entry names the passages read). Result: the count of entries of the step."""
    checked = json.loads(paths.local(result['file']).read_text(encoding='utf-8'))
    entries = [dict(step=step, check=qualified, item=item_key(qualified.split('.', 1)[1], row), row=row,
                    file=result['file'], reason=OPEN_WORK_REASON, passages=[])
               for qualified, rows in checked['remaining'].items() for row in rows]
    state['open_work'] = [entry for entry in state.get('open_work', []) if entry.get('step') != step] + entries
    return len(entries)


def rerun_order():
    """The steps of option --rerun, in the order of the build."""
    return FIRST_STEPS + list(AGENT_STEPS) + REASONING_STEPS + [GATE_STEP, RECOVERY_STEP]


def rerun_from(out, state, step):
    """Prepare a new run of step and of each later step (module text, option --rerun). Changes state in place.
    Result: the entry of the key reruns. ValueError for an unknown step or when a target path exists."""
    order = rerun_order()
    if step not in order:
        raise ValueError(f'--rerun {step}: no such step; steps: {", ".join(order)}')
    steps = order[order.index(step):]
    if any(name in AGENT_STEPS for name in steps) and 'clear-derived' not in steps:
        steps = ['clear-derived'] + steps
    number = len(state.get('reruns', [])) + 1
    suffix = f'before-rerun-{number}'
    out = Path(out)
    moves = []
    for name in steps:
        if name not in AGENT_STEPS and name not in MARKER_STEPS:
            continue
        marker = out / AGENT_DONE_DIR / f'{name}.json'
        if marker.is_file():
            moves.append((marker, marker.with_name(f'{name}.{suffix}.json')))
        for result in sorted((out / CHECKS_DIR).glob(f'{name}.*.json')):
            attempt = re.fullmatch(re.escape(name) + r'\.([0-9]+)\.json', result.name)
            if attempt:
                moves.append((result, result.with_name(f'{name}.{attempt.group(1)}.{suffix}.json')))
        if name == REVIEW_STEP and (out / REVIEW_DIR).is_dir():
            moves.extend((folder, folder.with_name(f'{folder.name}.{suffix}'))
                         for folder in sorted((out / REVIEW_DIR).iterdir())
                         if folder.is_dir() and folder.name.isdigit())
    existing = [str(target) for _, target in moves if target.exists()]
    if existing:
        raise ValueError(f'--rerun {step}: the target paths exist: {", ".join(existing)}; nothing moved')
    for source, target in moves:
        source.rename(target)
    checks, records = state.get('step_checks') or {}, state.get('records') or {}
    entry = dict(number=number, step=step, steps=steps, suffix=suffix,
                 moved=[[str(source), str(target)] for source, target in moves],
                 step_checks={name: checks.pop(name) for name in steps if name in checks},
                 records={name: records.pop(name) for name in steps if name in records})
    state['finished'] = [name for name in state.get('finished', []) if name not in steps]
    state['open_work'] = [item for item in state.get('open_work', []) if item.get('step') not in steps]
    state.setdefault('reruns', []).append(entry)
    return entry


def gate_inputs(out, cq_file=None, cq_expect=None):
    """The arguments of kb/ontology.py gate for the step gate: --out OUT, the map index of step spans
    (load_sources.MAP_INDEX) with --map-root out=OUT, and --cq-file and --cq-expect when given."""
    arguments = ['gate', '--out', out, '--maps-index', Path(out) / load_sources.MAP_INDEX,
                 '--map-root', f'{load_sources.MAP_ROOT}={out}']
    if cq_file is not None:
        arguments += ['--cq-file', cq_file]
    if cq_expect is not None:
        arguments += ['--cq-expect', cq_expect]
    return arguments


def run_gate(db, out, cq_file=None, cq_expect=None):
    """Step gate (module text, Step gate): run kb/ontology.py gate on db with the inputs of gate_inputs. The command
    writes OUT/gate.json, OUT/gate.ttl and OUT/defects/. Result: dict(file, inputs, status, consistent, violates):
    status maps each check of gate.json with a status (SECTION.NAME, open_work and oops) to its status; consistent is the key consistent of
    derived.check_owl (None when the check gives an error); violates is the count of kb:violates facts. Without the
    checks.json of the KB folder the gate reads kb/checks.json (passages.CHECKS_FILE), and the result also holds note."""
    arguments = [str(value) for value in gate_inputs(out, cq_file, cq_expect)]
    kb_file, options, note = passages.kb_checks(db), [], {}
    if not kb_file.exists():
        checks = passages.read_checks(kb_file)[1] or {}
        absent = [name for name in ('as_of', 'cq', 'declaration', 'upper') if name not in checks]
        options = ['--checks', passages.CHECKS_FILE]
        note = dict(note=f'The file {kb_file} is absent. The gate used {passages.CHECKS_FILE}. Keys that no checks file '
                         f'states: {", ".join(absent)}. Without as_of the gate has no date and counts each record. Without '
                         'cq it reads no competency question. Without declaration and upper, the check structure knows no '
                         'declaration predicate and no upper class.')
    run_program('ontology.py', '--db', db, *options, *arguments)
    result_file = Path(out) / 'gate.json'
    result = json.loads(result_file.read_text(encoding='utf-8'))
    status = {}
    for section in ('source', 'derived'):
        for name, value in (result.get(section) or {}).items():
            if isinstance(value, dict) and 'status' in value:
                status[f'{section}.{name}'] = value['status']
    for key in ('open_work', 'oops'):
        if isinstance(result.get(key), dict) and 'status' in result[key]:
            status[key] = result[key]['status']
    derived = result.get('derived') or {}
    return dict(file=str(result_file), inputs=arguments[1:], status=status,
                consistent=(derived.get('check_owl') or {}).get('consistent'), violates=derived.get('violates'), **note)


def error_recovery_stop(out, db, source_list, domain, report):
    """Step recovery (module text, Error document). report: the result of kb/error_document.py write_report. Result:
    (stop, record). stop is None when the marker file OUT/agent-done/recovery.json exists or when the error document
    holds no line; record is then the record of the step: lines, and with the marker file the keys marker,
    recovered, open_work (counts of the entries of the marker file) and rerun (the step that the agent names, or
    None). Else stop holds the step, the description, the marker file and the inputs, with the prompt file
    RECOVERY_PROMPT. ValueError when the marker file is no JSON object with the lists recovered and open_work, or
    when its rerun is neither null nor a step of rerun_order."""
    marker = Path(out) / AGENT_DONE_DIR / f'{RECOVERY_STEP}.json'
    if marker.is_file():
        data = json.loads(marker.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not all(isinstance(data.get(key), list)
                                                 for key in ('recovered', 'open_work')):
            raise ValueError(f'{marker}: give a JSON object with the lists recovered and open_work')
        if data.get('rerun') is not None and data['rerun'] not in rerun_order():
            raise ValueError(f"{marker}: rerun {data['rerun']!r} is no step; give null or one of the steps: "
                             + ', '.join(rerun_order()))
        return None, dict(lines=report['lines'], marker=str(marker), recovered=len(data['recovered']),
                          open_work=len(data['open_work']), rerun=data.get('rerun'))
    if not report['lines']:
        return None, dict(lines=0)
    return {'step': RECOVERY_STEP, 'description': RECOVERY_DESCRIPTION, 'marker': str(marker),
            'inputs': {'skill': SKILL, 'db': str(db), 'source_list': str(source_list), 'out': str(out),
                       'domain': domain, 'errors': str(Path(out) / error_document.ERRORS_FILE),
                       'report': report['file'], 'lines': report['lines'], 'prompt': RECOVERY_PROMPT}}, None


def build(db, source_list, out, max_ocr_agents, domain=None, domain_label=None,
          short_pdf_pages=extract.SHORT_PDF_PAGES, extractions=None, cq_file=None, cq_expect=None, rerun=None,
          wait_for_reviewed_maps=None, language_check=None, recovery=False, locations=None):
    """Run the steps from the last finished step. Returns the state: it holds `next` when an agent step waits.
    rerun: a step that runs again with each later step (rerun_from), or None. wait_for_reviewed_maps: true to make
    step maps wait for the status reviewed of each map, false for the default, None for the value of the state
    (module text, Map review). language_check: the mode of step language-check (wait or log, LANGUAGE_MODES), or None
    for the value of the state (module text, Language check). recovery: true for a request of the user to run step
    recovery after step gate (module text, Error document); a recovery that finished earlier runs again. locations: the
    count of text files and of span keys in the lists of step decision-review (0: all), or None for the value of the state,
    else LOCATION_LIMIT and SPAN_KEY_LIMIT.
    ValueError when OUT/build-state.json holds other options (RUN_OPTIONS) than the call. cq_file and cq_expect: the
    competency query file and its expectation file of the step gate, or None for the value of OUT/build-state.json
    (GATE_OPTIONS)."""
    if max_ocr_agents < 1:
        raise ValueError('--max-ocr-agents must be 1 or more')
    if language_check is not None and language_check not in LANGUAGE_MODES:
        raise ValueError(f"--language-check must be {' or '.join(LANGUAGE_MODES)}")
    if short_pdf_pages < 1:
        raise ValueError('--short-pdf-pages must be 1 or more')
    if locations is not None and locations < 0:
        raise ValueError('--locations must be 0 or more; 0 gives each text file and each span')
    db, source_list, out = Path(db).absolute(), Path(source_list).absolute(), Path(out).absolute()
    settings.require_engineering_path(db, allow_unified=False)
    require_writer(db)       # before the first step: the extraction of a file with another writer has no use
    domain, domain_label = load_sources.kb_domain(db, domain, domain_label)
    cq_file = Path(cq_file).absolute() if cq_file is not None else None
    cq_expect = Path(cq_expect).absolute() if cq_expect is not None else None
    out.mkdir(parents=True, exist_ok=True)
    state = read_state(out)
    # Without --extractions, the key extractions of kb.json in the KB folder, else $PWD/_local/sources/NAME
    # (extract.kb_extractions). Without the option and without the key, a state with a folder keeps that folder:
    # a resume from another working directory then computes no other default folder.
    extractions_from_kb = extractions is None
    if extractions is not None:
        extractions = Path(extractions).absolute()
    elif not extract.has_extractions_key(db.parent) and state.get('extractions') is not None:
        extractions = paths.local(str(Path(state['extractions']).expanduser()))
    else:
        extractions = extract.kb_extractions(db.parent)
    options = dict(db=paths.stored(db), source_list=paths.stored(source_list), max_ocr_agents=max_ocr_agents,
                   short_pdf_pages=short_pdf_pages, domain=domain, domain_label=domain_label,
                   extractions=paths.stored(extractions) if extractions is not None else None)
    # A state without a folder of the Docling extractions (extractions None) takes the folder of the key extractions
    # of kb.json or the default folder: the command writes the new value into the state and gives no error.
    # A state of an earlier version holds absolute paths: paths.portable makes them comparable.
    differ = [key for key in RUN_OPTIONS if key in state and paths.portable(state[key]) != options[key]
              and not (key == 'extractions' and extractions_from_kb and state[key] is None)]
    if differ:
        raise ValueError(f"{out / STATE_FILE} holds another value of {', '.join(differ)}: "
                         + '; '.join(f'{key} {state[key]!r}, given {options[key]!r}' for key in differ)
                         + '; the finished steps belong to the stored values; use another --out')
    state.update(options, out=paths.stored(out))
    state.pop('next', None)
    if rerun is not None:
        rerun_from(out, state, rerun)
        write_state(out, state)
    for key, value in (('cq_file', cq_file), ('cq_expect', cq_expect)):
        if value is None:
            continue
        if paths.portable(state.get(key)) != paths.stored(value) and GATE_STEP in state['finished']:
            # Another gate input than the input of the finished gate: step gate runs again.
            state['finished'].remove(GATE_STEP)
        state[key] = paths.stored(value)
    cq_file, cq_expect = (str(paths.local(state[key])) if state.get(key) else None for key in GATE_OPTIONS)
    if wait_for_reviewed_maps is not None:
        state['wait_for_reviewed_maps'] = bool(wait_for_reviewed_maps)
    wait_for_reviewed_maps = bool(state.get('wait_for_reviewed_maps', False))
    if language_check is not None:
        state['language_check'] = language_check
    language_check = state.get('language_check')
    if locations is not None:
        state['locations'] = locations
    if recovery:
        # A request of the user: step recovery runs after step gate. A finished recovery runs again, and its marker
        # file moves aside (rerun_from).
        if RECOVERY_STEP in state['finished']:
            rerun_from(out, state, RECOVERY_STEP)
        state['recovery'] = True
        write_state(out, state)
    if 'import' in state['finished'] and LANGUAGE_STEP not in state['finished']:
        # A build state before step language-check: the step finishes with no check, and the finished import stays.
        # A check of the sources needs --rerun language-check.
        state['finished'].append(LANGUAGE_STEP)
        state.setdefault('records', {})[LANGUAGE_STEP] = dict(mode=None, languages={}, undetermined=[],
                                                               reason=LANGUAGE_EARLIER_STATE)
    if 'spans' in state['finished'] and not (out / load_sources.MAP_INDEX).is_file():
        # Span files of an earlier format: step spans runs again and writes the map index of the gate.
        state['finished'].remove('spans')

    def finish(step, record=None):
        state['finished'].append(step)
        state.setdefault('records', {})[step] = record or {}
        write_state(out, state)

    def stop(waiting):
        waiting['inputs'].update(step_commands())
        state.update(status='waiting', next=waiting)
        write_state(out, state)
        return state

    waiting = language_start_stop(out, source_list, language_check, state)
    if waiting:
        return stop(waiting)
    for step in FIRST_STEPS:
        if step in state['finished']:
            continue
        if step == 'pdf':
            waiting = pdf_stop(out, short_pdf_pages, max_ocr_agents)
        elif step == 'pdf-recovery':
            waiting = recovery_stop(out)
        elif step == LANGUAGE_STEP:
            waiting, record = language_stop(out, source_list, language_check)
            if not waiting:
                finish(step, record)
                continue
        elif step == MAPS_STEP:
            waiting = maps_stop(out, db, source_list, wait_for_reviewed_maps)
            if not waiting:
                finish(step, {item['id']: status for item, status in map_sources(out, db, source_list)})
                continue
        else:
            finish(step, run_step(step, db, source_list, out, domain, domain_label, short_pdf_pages, extractions,
                                  state))
            continue
        if waiting:
            return stop(waiting)
        finish(step)
    for step in AGENT_STEPS:
        if step in state['finished']:
            continue
        attempts = state.setdefault('step_checks', {}).setdefault(step, [])
        if step == REVIEW_STEP:
            batches = review_step(out, db, attempts, source_list, (state['locations'],) * 2
                                  if state.get('locations') is not None else (LOCATION_LIMIT, SPAN_KEY_LIMIT))
            write_state(out, state)
            if batches is None:
                finish(step, dict(checks=attempts[-1]['file'], counts=attempts[-1]['counts'],
                                  open_work=record_open_work(state, step, attempts[-1])))
                continue
            waiting = agent_stop(out, step, db, source_list, max_ocr_agents, domain)
            waiting.pop('marker')
            waiting['inputs']['batches'] = batches
            waiting['inputs']['remaining'] = dict(file=attempts[-1]['file'], counts=attempts[-1]['remaining_counts'])
            return stop(waiting)
        if step == LINK_STEP and not attempts and not any(
                schema != 'knowledge_base' for *_, schema in import_entries(out, source_list)):
            finish(step, {'imported': 0})
            continue
        if (out / AGENT_DONE_DIR / f'{step}.json').is_file():
            attempts.append(check_agent_step(out, step, db, len(attempts) + 1))
            write_state(out, state)
        if attempts:
            # The agent of the step ran once. The remaining items of the last check become open work.
            last = attempts[-1]
            finish(step, dict(checks=last['file'], counts=last['counts'], open_work=record_open_work(state, step, last)))
            continue
        waiting = agent_stop(out, step, db, source_list, max_ocr_agents, domain)
        if step == 'terms':
            waiting['inputs']['documents'] = term_documents(out, source_list, db)
        elif step == LINK_STEP:
            waiting['inputs'].update(link_inputs(out, db, source_list))
        return stop(waiting)
    for step in REASONING_STEPS:
        if step not in state['finished']:
            finish(step, run_step(step, db, source_list, out, domain, domain_label, short_pdf_pages, extractions))
    if GATE_STEP not in state['finished']:
        finish(GATE_STEP, run_gate(db, out, cq_file, cq_expect))
    state['errors'] = error_document.write_report(out)
    if state.get('recovery') and RECOVERY_STEP not in state['finished']:
        waiting, record = error_recovery_stop(out, db, source_list, domain, state['errors'])
        if waiting:
            return stop(waiting)
        state['recovery'] = False
        finish(RECOVERY_STEP, record)
    state['status'] = 'complete'
    write_state(out, state)
    return state


def main(argv=None):
    batch_actions = {'prepare-batch', 'inspect-batch', 'advance-batch-pdf', 'retry-batch-pdf-recovery',
                     'extend-batch-pdf',
                     'mark-batch-ready', 'import-batch'}
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] in batch_actions:
        return source_batch_main(arguments)
    if arguments and arguments[0] == 'locations':
        return locations_main(arguments[1:])
    if arguments and arguments[0] == 'meaning-batches':
        return meaning_batches_main(arguments[1:])
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, required=True, help='database file; created when it does not exist')
    parser.add_argument('--source-list', type=Path, required=True, metavar='FILE')
    parser.add_argument('--out', type=Path, required=True, metavar='DIR')
    parser.add_argument('--max-ocr-agents', type=int, required=True, metavar='N',
                        help='largest count of PDF agents that run at the same time')
    parser.add_argument('--short-pdf-pages', type=int, default=extract.SHORT_PDF_PAGES, metavar='N',
                        help='page count of a short PDF and maximum page count of a window')
    parser.add_argument('--domain', metavar='ID',
                        help='kb_domain row of the knowledge base, for steps seed and import; default: the key '
                             'domain of kb.json in the folder of --db')
    parser.add_argument('--domain-label', metavar='TEXT',
                        help='label of the row of --domain; default: the key domain_label of kb.json in the folder '
                             'of --db when the domain equals the key domain, else the domain')
    parser.add_argument('--extractions', type=Path, metavar='DIR',
                        help='folder of the Docling extractions of the knowledge base; steps extract and '
                             'pdf-assemble copy each DoclingDocument file there and write its location into the '
                             'source list; default: the key extractions of kb.json in the folder of --db, else '
                             '$PWD/_local/sources/NAME with NAME the name of that folder')
    parser.add_argument('--cq-file', type=Path, metavar='FILE',
                        help='competency query SQL file of step gate (kb/ontology.py gate --cq-file); without it, '
                             'the gate checks cq get the status ERROR')
    parser.add_argument('--cq-expect', type=Path, metavar='FILE',
                        help='expectation file of the competency questions of step gate (kb/ontology.py gate '
                             '--cq-expect)')
    parser.add_argument('--rerun', metavar='STEP',
                        help='run STEP and each later step again; moves their earlier records aside (module text, '
                             'option --rerun)')
    parser.add_argument('--wait-for-reviewed-maps', action=argparse.BooleanOptionalAction, default=None,
                        help='step maps waits until the user sets kb:status reviewed in each map file; '
                             '--no-wait-for-reviewed-maps: the import runs on a map with kb:status proposed (the '
                             'default); a finished step maps takes a new value with --rerun maps (module text, Map '
                             'review)')
    parser.add_argument('--recovery', action='store_true',
                        help='request of the user: after step gate, the agent step recovery tries to recover each '
                             'failed file and to link each record of the error document, one by one (module text, '
                             'Error document)')
    parser.add_argument('--language-check', choices=LANGUAGE_MODES, metavar='MODE',
                        help='answer of the user to the language check warning: wait (wait for the user) or log (log '
                             'only); the command stores it (module text, Language check)')
    parser.add_argument('--locations', type=int, metavar='N',
                        help='count of text files of one decision and of span keys of one text file in the lists of step '
                             f'decision-review; 0 gives all; default: {LOCATION_LIMIT} files and {SPAN_KEY_LIMIT} span '
                             'keys; the command stores the value')
    args = parser.parse_args(argv)
    try:
        state = build(args.db, args.source_list, args.out, args.max_ocr_agents, args.domain, args.domain_label,
                      args.short_pdf_pages, args.extractions, args.cq_file, args.cq_expect, args.rerun,
                      args.wait_for_reviewed_maps, args.language_check, args.recovery, args.locations)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
    print(paths.dumps(state, indent=1, ensure_ascii=False))


def locations_main(argv):
    """The command locations."""
    parser = argparse.ArgumentParser(prog='build.py locations', description='Show the text files, the spans and the text of '
                                     'each occurrence of a written form in the output folder of a build.')
    parser.add_argument('--out', type=Path, required=True, metavar='DIR')
    parser.add_argument('--form', required=True, metavar='TEXT')
    parser.add_argument('--document', default='', metavar='ID', help='document ID, for example doc:a; default: each document')
    parser.add_argument('--locations', type=int, metavar='N',
                        help=f'count of listed text files and of listed spans of one file; 0 gives all; default: '
                             f'{LOCATION_LIMIT} files and {SPAN_KEY_LIMIT} spans')
    parser.add_argument('--characters', type=int, default=TEXT_CHARACTERS, metavar='N',
                        help='characters on each side of an occurrence; default: %(default)s')
    args = parser.parse_args(argv)
    if min(args.locations or 0, args.characters) < 0:
        parser.error('--locations and --characters take 0 or more')
    limits = (LOCATION_LIMIT, SPAN_KEY_LIMIT) if args.locations is None else (args.locations,) * 2
    try:
        result = locations(args.out.absolute(), args.form, args.document, *limits, args.characters)
    except (OSError, ValueError, KeyError) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(paths.dumps(result, indent=1, ensure_ascii=False))
    return 0


def source_batch_main(argv):
    """Prepare, inspect, review or import one resumable source batch."""
    parser = argparse.ArgumentParser(description='Prepare, review or import one source batch')
    sub = parser.add_subparsers(dest='action', required=True)
    prepare = sub.add_parser('prepare-batch', help='prepare a separate one-source extraction batch')
    prepare.add_argument('--source-list', type=Path, required=True)
    prepare.add_argument('--source-id', required=True)
    prepare.add_argument('--out', type=Path, required=True, help='new or matching batch directory')
    prepare.add_argument('--kb-revision', required=True, help='coordinator-supplied KB revision identifier')
    prepare.add_argument('--pdf-pages', metavar='START-END',
                         help='optional inclusive physical PDF page range, for example 94-96')
    inspect = sub.add_parser('inspect-batch', help='read-only validation and review of one batch')
    inspect.add_argument('--batch', type=Path, required=True)
    advance = sub.add_parser('advance-batch-pdf', help='check window outputs and advance PDF extraction or recovery')
    advance.add_argument('--batch', type=Path, required=True)
    retry_recovery = sub.add_parser('retry-batch-pdf-recovery',
                                    help='recheck a corrected rejected PDF recovery artifact and resume assembly')
    retry_recovery.add_argument('--batch', type=Path, required=True)
    extend = sub.add_parser('extend-batch-pdf', help='widen a completed selected PDF page range')
    extend.add_argument('--batch', type=Path, required=True)
    extend.add_argument('--pages', required=True, metavar='START-END')
    ready = sub.add_parser('mark-batch-ready', help='mark a reviewed batch ready for coordinator import')
    ready.add_argument('--batch', type=Path, required=True)
    ready.add_argument('--media-root', type=Path, help='explicit root for local relative media references')
    load = sub.add_parser('import-batch', help='import one ready batch into an existing KB')
    load.add_argument('--batch', type=Path, required=True)
    load.add_argument('--db', type=Path, required=True)
    load.add_argument('--kb-revision', required=True, help='must match the manifest provenance identifier')
    load.add_argument('--restore-missing', action='store_true',
                      help='restore missing source, ontology or media records from a reviewed batch')
    load.add_argument('--media-root', type=Path, help='explicit root for local relative media references')
    args = parser.parse_args(argv)
    try:
        if args.action == 'prepare-batch':
            result = load_sources.prepare_batch(args.source_list, args.source_id, args.out, args.kb_revision,
                                                args.pdf_pages)
        elif args.action == 'inspect-batch':
            result = load_sources.inspect_batch(args.batch)
        elif args.action == 'advance-batch-pdf':
            result = load_sources.advance_batch_pdf(args.batch)
        elif args.action == 'retry-batch-pdf-recovery':
            result = load_sources.retry_batch_pdf_recovery(args.batch)
        elif args.action == 'extend-batch-pdf':
            result = load_sources.extend_batch_pdf(args.batch, args.pages)
        elif args.action == 'mark-batch-ready':
            result = load_sources.mark_batch_ready(args.batch, args.media_root)
        else:
            result = load_sources.import_batch(args.batch, args.db, args.kb_revision, args.media_root,
                                               restore_missing=args.restore_missing)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(paths.dumps(result, indent=1, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
