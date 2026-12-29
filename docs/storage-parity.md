# Storage parity of SQLite and PostgreSQL

This inventory names each reader and writer of a knowledge base and its state on PostgreSQL. [Choose the storage of a project](../kb/RESOURCES.md#choose-the-storage-of-a-project) describes the settings.

States: `works` gives the same records as the file, `refused` gives an error that names the tools that work, and `not built` means that the command reads SQLite files only and reads no storage setting.

## Rules for each tool of the knowledge server

- Callers: an MCP client through `kb/resources.py mcp`, the project launcher `run.py`, and `harness/operations.py`.
- Permission, SQLite: the catalogue of the project and the rights of the file. A private file needs an owner-only mode.
- Permission, PostgreSQL: the role of the profile, its right on the schema, and the row rules of the server.
- Transaction, SQLite: one read-only connection for each file. The full server keeps it open between calls.
- Transaction, PostgreSQL: one read-only transaction with `REPEATABLE READ` for each call and collection.
- Files, SQLite: the database, `kb.json`, the word index and the vector files of the user cache.
- Files, PostgreSQL: `storage.json`, `postgresql.json` and the password file. No index file: the server holds the word index and ranks the matches. The process keeps no table of the collection, and it opens no SQLite database for it. A search receives the number, the ID and the score of each match, and the related rules of the reply. Test: `tests/test_postgres_search.py`, `WithoutServer`, `Server`.
- Route `parallel`: each tool reads the file and the server collection of one alias, and each record names its store (`kb/parallel_read.py`). Private notes come from the file. Test: `tests/test_parallel_mode.py`, `Reads`.
- Connection: a process keeps one connection for each profile between two calls, and sets the role, the `search_path` and the settings back before each reuse. Test: `Reads`.
- Failure: `ALIAS: REASON` for an exact call, and the outcome `incomplete` or `unavailable` of one source for a search. The other sources answer. A line without an answer ends at the client limit with the cause `outage`. A line that ends during a call starts the call again, at one revision of one copy. Test: `tests/test_outage_recovery.py`, `Outage`.
- Offline copy: it answers after an outage, another server or an earlier revision. A refused login, a denied access, a wrong certificate, an absent extension, an invalid query and an empty result open no other copy. Test: `Outage`, `Return`.

- Read version 1 (`operation_version`, `cursor`, `definition_source` and the frontier of `impact`) and `deterministic` of `find_rules`: the server gives the records and the refusals of the file. `database_work` counts the work of one store, so a page of the two stores can end at another link. A complete walk gives the same links. Test: `tests/test_postgres_reasoning.py`, `Versioned`, `Restricted`.
- Start of the server: the native launcher and the project runtime read a server collection, and they name the cause `driver` without `psycopg`. A hook call opens no line to the server. Test: `tests/test_postgres_package.py`.

## Tools of the knowledge server

- `list_kbs`: reply with one row for each alias. State: `works`. Test: `tests/test_postgres_routing.py`, `Access`.
- `search_kbs`: reply with matches, source states and a page. State: `works` for each kind (statement, passage, fact, resource, media, discovery and rule), for each mode and for each filter. The matches, their order, `bm25`, the word corrections and the suggestions equal those of the file with a word index. The last digits of `bm25` can differ, because the server adds the parts of a sum in another way. A search whose time ends gives matches of its mode with the index state `deadline-exceeded`, for up to `rest_seconds` of the profile after the limit. The related rules of a source equal those of the file. Two records whose `bm25` differs in the last digits only can change places. A collection with the plain table `kb_search_text`, or without the stored word index, gives the same matches in a longer time. The table must hold each text that kb/RESOURCES.md names. A server stores no page with the character NUL (`kb_refused` names it), so such a page is absent from the matches and from the counts that give `relevance`. The file and the server can give another last digit of `similarity`. A collection of an earlier program gives the kinds `resource`, `media` and `discovery` after its next `load` or `vectors --save`; before it, `kinds_not_supported` names them. The modes `semantic` and `hybrid` need the user setting, the extension `vector` and loaded vectors; a further model of `vector_models` has no vectors on the server. Test: `tests/test_postgres_reasoning.py`, `Equal`, `Larger`, `Restricted`, `Vectors`, `tests/test_postgres_search.py`, `Server`, `Larger`, `Earlier`, `tests/test_postgres_pages.py`, `Searches`, `Meaning`, and `Parity`, `Refusals`.
- `statements`: reply with a page of statements. State: `works`. Test: `Parity`.
- `passages`: reply with a page of passages. State: `works`. Test: `Parity`.
- `facts`: reply with a page of facts. State: `works`, with proof, attestations, conflicts and `time_limit`. Test: `Parity`, `Equal`.
- `statement_source`: reply with one statement and its edition. State: `works`. Test: `Parity`.
- `passage_source`: reply with one passage and its edition. State: `works`. Test: `Parity`.
- `fact_record`: reply with one fact. State: `works`. The three exact reads `statement_source`, `passage_source` and `fact_record` of a server also hold `revision` and `record_sha256`. The digest equals the digest of the file. A role with a row rule gets the freshness `unknown` for a derived fact. Test: `Parity`, `Restricted`.
- `search_autocomplete`: reply with written forms of the word index. State: `works`. Test: `Equal`, `Restricted`.
- `meanings`: reply with meanings of a written form. State: `works` for a collection with meanings. Test: `Equal`, `Restricted`.
- `impact`: reply with the dependents of a record. State: `works`. Test: `Equal`, `Restricted`.
- `answer_goal`: reply with the proof of one statement. State: `works`. Test: `Equal`.
- `consult_case`: reply with the conclusions of a case. State: `works`. Test: `Equal`.
- `find_rules`: reply with the ranked text rules. A published rule without an activation is in `inactive_candidates` only. State: `works`; the order uses the words, also with vector search on. Test: `Equal`.
- `discover`: reply with reviewed resources. State: `works`. Test: `tests/test_postgres_pages.py`, `Tools`.
- `select`: reply with the resources of a decision. State: `works`. Test: `Tools`.
- `get`: reply with one resource. State: `works`. Test: `Tools`, `Changes`.
- `evaluate`: reply with the result of a resource rule. State: `works`. Test: `Tools`.
- `source`: reply with the source of a resource. State: `works`. Test: `Tools`.
- `discovery_record`: reply with one source candidate. State: `works`. Test: `Tools`, `Changes`.
- `media_record`: reply with one figure or media record. State: `works`. The seven tools refuse a collection without their tables. Test: `Tools`, `Refusals`.
- `private_records`: reply with private notes. State: `refused`; private notes stay in the owner-only file. Test: none for this tool.
- `private_record_exact`: reply with one private note. State: `refused`. Test: none for this tool.

## Other readers

- `kb/kb_stats.py`: counts for each collection, read-only. State: the counts `documents`, `editions`, `sections`, `passages`, `statements` and `facts` work, and the counts of the pages, the media records and the resources. Each other count has the reason `server_copy`. Test: `Access`, `Tools`.
- `kb/writing_profile.py`: rules of `controlled-language` for the writing brief. State: a collection with a PostgreSQL route gives the diagnostic `lookup_failed`. No file answers in its place. Test: `tests/test_storage_routing.py`, `Files`.
- `kb/resources.py storage`: settings and the copy of each alias. State: `works`. `accept` takes the present server as the known one. `check` also gives the state of each server database in `servers`. Test: `Command`, `tests/test_outage_recovery.py`, `Return`, and `tests/test_server_admin.py`, `Records`.
- `harness/operations.py` and `harness/cli.py`: calls of the tools above. State: as each tool. `eng_sk recall --source knowledge` names the copy of each collection in `copies`. Test: `tests/test_postgres_routing.py`, `Outage`, and `tests/test_storage_routing.py`, `OfflineCopy`.
- `kb/resources.py --db`: one named SQLite file. State: `not built`. When this file is not the present writer, standard error and `copy` of each reply name the unread store. Test: `tests/test_resources.py`.
- `kb/local_ui.py`: the catalogue of the project, as the knowledge server. It takes no `--db`. State: as each tool.
- Each command with a database file as its argument: it reads this file and opens no server. One JSON line on standard error names the store that it does not read. Test: `tests/test_one_writer.py`, `Commands` and `Programs`.
- `kb/search_index.py`, `kb/vector_index.py`, `kb/rule_search.py`: word, vector and rule indexes of a file. State: `not built`.
- `kb/export_entities.py`, `kb/compare_sources.py`, `kb/gaps.py`, `kb/links.py`: reports of one file. State: `not built`.
- `skills/knowledge-search/c4_review.py`: a review of one file. State: `not built`.
- `kb/server_admin.py`: `setup`, `backup` and `restore` of a server database, with `pg_dump` and `pg_restore`. No form for a file: copy the SQLite file. State: `works` for PostgreSQL. Test: `tests/test_server_admin.py`.
- `harness/knowledge_retrieval.py`: the searches and the exact reads of DreamOn. State: `works`. Test: `tests/test_postgres_pages.py`, `Tools`.
- `kb/vocabulary_projection.py`: the stored meaning of a concept of the bundled vocabulary. State: `works`. Test: `tests/test_postgres_reasoning.py`, `Versioned`.
- `benchmarks/server_search.py`: comparison of a file and a server, with invented records or with a real file. State: `works`. Test: `WithoutServer` of `tests/test_postgres_pages.py`.
- `kb/benchmark.py`, the other commands of `benchmarks/`, `harness/benchmark/`: measurements on files. State: `not built`.
- `installers/`: they register the server and leave `storage.json` with the owner. State: no database access.

## Writers

`kb/collection_load.py` writes the store that is the writer of a collection. Test: `tests/test_postgres_loading.py` for the server and `tests/test_collection_load.py` for a file.

- `stage`, `compare`: copy a file to the server and compare it. `compare` counts the records of the file only, of the server only, of both and with two contents. State: `works`. Test: `Stage`, and `Writes` of `tests/test_parallel_mode.py`.
- `switch`, `export`: change the writer in both directions. State: `works`. A published rule without an activation is in `inactive_candidates` of the reply, and it answers from the file after the switch. Test: `Writer`, `WayBack`, `ReleaseTests` of `tests/test_publication.py`.
- Route `parallel`: `switch --to parallel` makes an empty server collection and copies no record. `load`, `withdraw`, `correct-literal`, `sources` and `kb/ingest_loop.py --kb` write into the file and into the server with one operation ID, and `settle` completes a write that one store does not hold (`kb/parallel_store.py`). The commands below with `not built` write into the file only. State: `works`. Test: `tests/test_parallel_mode.py`, `Selection`, `Writes` and `OpenWrites`.
- `refresh`: brings the offline copy to the present state. It fetches the records that `kb_change` names since the revision of the file. State: `works`. Test: `tests/test_outage_recovery.py`, `Refresh`.
- `settle` and `--operation-id`: the receipt of a write without an answer. State: `works` for `load`, `withdraw`, `correct-literal` and `sources` on the server; a file keeps no receipt. `stage`, `switch`, `create` and `vectors` compare the present state at a repeated call. `kb/ingest_loop.py` uses its own work state. Test: `tests/test_outage_recovery.py`, `OpenWrites`.
- `create`: an empty collection on the server. State: `works`. Test: `NewCollection`.
- `rights`: the rights of a role to read, to keep an offline copy and to write, and their removal. State: `works` for a server; the rights of a file belong to the system. Test: `tests/test_server_admin.py`, `Records`.
- `load`, `withdraw`, `correct-literal`, `sources`: the rules of `kb/ontology.py` and `kb/load_sources.py`. State: `works`; equal records on both stores. On the server, triggers change the word index in the same transaction, and a `load` gives a collection of an earlier version its word index. The first write of the owner gives the tables of an earlier version the present form: `ALTER TABLE` lets `statement_kind`, `kind`, `definition_kind`, `method` and `occurrences` take an empty value, and `kind` takes `rdf_property`. Each stored row stays. Test: `DirectWrites`, and `tests/test_postgres_search.py`, `Earlier`.
- `vectors`: stored vectors of a file. State: `works`. Test: `Vectors`.
- `kb/publication.py publish`: selected records of a file or of a server collection go to a shared collection. State: `works` with a server as the destination. Test: `tests/test_publication.py`, `ReleaseTests`, `LibraryTests`.
- `kb/publication.py received`, `activate`: the visible publications, and the rules that answer in one project. State: `works`. Test: `RightsTests`, `PublishTests`.
- `kb/publication.py refresh`: a shared collection changes the file of a local variant. State: `works` for a file. Test: `RefreshTests`.
- `kb/ingest_loop.py --kb ALIAS`: the source batches. State: `works`, also for two loops with their own work folders at one time. Test: `DirectWrites`.

Each other writer changes SQLite files only. State: `not built`. Each of them calls `require_writer` of `kb/collection_store.py` before its first change and refuses a file with another writer, also without a marker and also for a new file. The check runs again under the lock of the file, so a `switch` during the wait for the lock stops the write. Test: `tests/test_one_writer.py`, `Decision`, `Match`, `Creation`, `Commands` and `UnderTheLock`; with a real `switch`, `tests/test_postgres_loading.py`, `Writer`. With the earlier file and the offline copy of one collection, both files refuse. Test: `tests/test_postgres_loading.py`, `TwoFiles`.

- Each of them writes into the one file of the knowledge base in a transaction and creates no second file (`kb/one_database.py`). Test: `tests/test_one_database.py`.
- Build and load: `kb/build.py`, `kb/load_sources.py`, `kb/ontology.py`, `kb/rdfimport.py`, `kb/table_import.py`, `kb/passages.py`, `kb/ocr.py`, `kb/sssom.py`.
- Change and merge: `kb/row_write.py`, `kb/merge_entities.py`, `kb/merge_kbs.py`, `kb/merge_labels.py`, `kb/promote.py`, `kb/update_kbs.py`, `kb/discovery.py`, `kb/improve.py`.
- Private notes: `kb/resource_private.py`.
- Repair and identity work: `tools/kb-identity/`.
