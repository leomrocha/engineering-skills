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
- Files, PostgreSQL: `storage.json`, `postgresql.json` and the password file. No index file.
- Failure: `ALIAS: REASON` for an exact call, and the outcome `incomplete` or `unavailable` of one source for a search. The other sources answer. A line without an answer ends at the client limit with the cause `outage`. A line that ends during a call starts the call again, at one revision of one copy. Test: `tests/test_outage_recovery.py`, `Outage`.
- Offline copy: it answers after an outage, another server or an earlier revision. A refused login, a denied access, a wrong certificate, an absent extension, an invalid query and an empty result open no other copy. Test: `Outage`, `Return`.

## Tools of the knowledge server

- `list_kbs`: reply with one row for each alias. State: `works`. Test: `tests/test_postgres_routing.py`, `Access`.
- `search_kbs`: reply with matches, source states and a page. State: `works` for the kinds statement, passage and fact and for the modes `auto`, `phrase`, `substring` and `exact`. Another mode, kind or filter gives `incomplete` and names the value. The word rules are the rules of a file, so `max connections` finds `max_connections`. The table `kb_search_text` must hold each text that kb/RESOURCES.md names. The order of the matches can differ from the order of a word index. Mode `phrase` also finds a part of a text without spaces, such as Chinese or Japanese, and a term of signs only; a file does not. Mode `exact` ignores the case of an ID; the word index of a file does not. Test: `Parity`, `Refusals`.
- `statements`: reply with a page of statements. State: `works`. Test: `Parity`.
- `passages`: reply with a page of passages. State: `works`. Test: `Parity`.
- `facts`: reply with a page of facts. State: `works`; `absent_fields` names the derived fields that the reply lacks. Test: `Parity`.
- `statement_source`: reply with one statement and its edition. State: `works`. Test: `Parity`.
- `passage_source`: reply with one passage and its edition. State: `works`. Test: `Parity`.
- `fact_record`: reply with one fact. State: `works`; `absent_fields` names the derived fields that the reply lacks. Test: `Parity`.
- `search_autocomplete`: reply with written forms of the word index. State: the source of the server has the outcome `incomplete`. Test: `tests/test_storage_routing.py`, `Files`, for a file.
- `meanings`: reply with meanings of a written form. State: `refused`. Test: `Refusals`.
- `impact`: reply with the dependents of a record. State: `refused`. Test: `Refusals`.
- `answer_goal`: reply with the proof of one statement. State: `refused`. Test: none for this tool.
- `consult_case`: reply with the conclusions of a case. State: `refused`. Test: none for this tool.
- `find_rules`: reply with the ranked text rules. State: `refused`. Test: none for this tool.
- `discover`: reply with reviewed resources. State: `refused`. Test: none for this tool.
- `select`: reply with the resources of a decision. State: `refused`. Test: none for this tool.
- `get`: reply with one resource. State: `refused`. Test: `Refusals`.
- `evaluate`: reply with the result of a resource rule. State: `refused`. Test: none for this tool.
- `source`: reply with the source of a resource. State: `refused`. Test: none for this tool.
- `discovery_record`: reply with one source candidate. State: `refused`. Test: `Refusals`.
- `media_record`: reply with one figure or media record. State: `refused`. Test: none for this tool.
- `private_records`: reply with private notes. State: `refused`; private notes stay in the owner-only file. Test: none for this tool.
- `private_record_exact`: reply with one private note. State: `refused`. Test: none for this tool.

## Other readers

- `kb/kb_stats.py`: counts for each collection, read-only. State: six counts work (`documents`, `editions`, `sections`, `passages`, `statements`, `facts`). Each other count has the reason `server_copy`. Test: `Access`.
- `kb/writing_profile.py`: rules of `controlled-language` for the writing brief. State: a collection with a PostgreSQL route gives the diagnostic `lookup_failed`. No file answers in its place. Test: `tests/test_storage_routing.py`, `Files`.
- `kb/resources.py storage`: settings and the copy of each alias. State: `works`. `accept` takes the present server as the known one. Test: `Command`, and `tests/test_outage_recovery.py`, `Return`.
- `harness/operations.py` and `harness/cli.py`: calls of the tools above. State: as each tool. `eng_sk recall --source knowledge` names the copy of each collection in `copies`. Test: `tests/test_postgres_routing.py`, `Outage`, and `tests/test_storage_routing.py`, `OfflineCopy`.
- `kb/resources.py --db`, `kb/local_ui.py`: one named SQLite file. State: `not built`.
- `kb/search_index.py`, `kb/vector_index.py`, `kb/rule_search.py`: word, vector and rule indexes of a file. State: `not built`.
- `kb/export_entities.py`, `kb/compare_sources.py`, `kb/gaps.py`, `kb/links.py`: reports of one file. State: `not built`.
- `skills/knowledge-search/c4_review.py`: a review of one file. State: `not built`.
- `kb/benchmark.py`, `benchmarks/`, `harness/benchmark/`: measurements on files. State: `not built`.
- `installers/`: they register the server and leave `storage.json` with the owner. State: no database access.

## Writers

`kb/collection_load.py` writes the store that is the writer of a collection. Test: `tests/test_postgres_loading.py` for the server and `tests/test_collection_load.py` for a file.

- `stage`, `compare`: copy a file to the server and compare it. State: `works`. Test: `Stage`.
- `switch`, `export`: change the writer in both directions. State: `works`. Test: `Writer`, `WayBack`.
- `refresh`: brings the offline copy to the present state. State: `works`. Test: `tests/test_outage_recovery.py`, `Refresh`.
- `settle` and `--operation-id`: the receipt of a write without an answer. State: `works` for `load`, `withdraw`, `correct-literal` and `sources` on the server; a file keeps no receipt. `stage`, `switch`, `create` and `vectors` compare the present state at a repeated call. `kb/ingest_loop.py` uses its own work state. Test: `tests/test_outage_recovery.py`, `OpenWrites`.
- `create`: an empty collection on the server. State: `works`. Test: `NewCollection`.
- `load`, `withdraw`, `correct-literal`, `sources`: the rules of `kb/ontology.py` and `kb/load_sources.py`. State: `works`; equal records on both stores. Test: `DirectWrites`.
- `vectors`: stored vectors of a file. State: `works` for the load; no tool searches them. Test: `Vectors`.
- `kb/ingest_loop.py --kb ALIAS`: the source batches. State: `works`, also for two loops with their own work folders at one time. Test: `DirectWrites`.

Each other writer changes SQLite files only. State: `not built`. `kb/build.py`, `kb/load_sources.py`, `kb/ontology.py` and `kb/ingest_loop.py` refuse a file with another writer. The other commands find a file without a write permission.

- Build and load: `kb/build.py`, `kb/load_sources.py`, `kb/ontology.py`, `kb/rdfimport.py`, `kb/table_import.py`, `kb/passages.py`, `kb/ocr.py`, `kb/sssom.py`.
- Change and merge: `kb/row_write.py`, `kb/merge_entities.py`, `kb/merge_kbs.py`, `kb/merge_labels.py`, `kb/promote.py`, `kb/update_kbs.py`, `kb/discovery.py`, `kb/improve.py`.
- Private notes: `kb/resource_private.py`.
- Repair and identity work: `tools/kb-identity/`.
