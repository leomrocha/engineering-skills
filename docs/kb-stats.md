# Knowledge base statistics

[Engineering Skills](../README.md) › [Architecture and implementation](../DOCUMENTATION.md#architecture-and-implementation)

`eng_sk kb-stats` counts the content of the knowledge bases of the authorized scope. The command reads the stores and writes only its own result folder. It starts no model, no import and no index build.

## Commands

```sh
eng_sk kb-stats
eng_sk kb-stats --mode exact
eng_sk kb-stats --db ALIAS
eng_sk kb-stats --path FILE.sqlite3
eng_sk kb-stats --compare A B
eng_sk kb-stats --copies
eng_sk kb-stats --copies --in DIR --path LIVE.sqlite3 --json
```

From a checkout: `uv run --offline --no-sync python -B scripts/eng_sk.py kb-stats`.

- `--mode fast` reads the storage, the schema, the row counts, the eligible records and the index states. This is the default. A count that needs a filter, a group or a comparison has the status `unavailable` with the reason `needs_exact`. For a store above 2 GiB, fast mode gives the highest `rowid` with the status `approximate`.
- `--mode exact` gives every count. It scans the tables and checks the foreign keys.
- `--db ALIAS` observes one collection. Repeat it for several.
- `--path FILE` observes a store outside the catalog. The command registers nothing.
- `--copies` lists each second database file of a knowledge base, see [Copies of a database](#copies-of-a-database).
- `--compare A B` reads two saved inventories and opens no store. `A` and `B` are result folders, `statistics.json` files, or folder names under the default output folder.
- `--output DIR` names the parent of the result folder. The default is `_local/benchmarks/kb-stats` in the current folder. `--no-save` writes no file. `--json` prints the complete result, and progress goes to the error stream.
- `--project DIR`, `--config FILE` and `--data-root DIR` name the scope. `--as-of DATE` sets the date of the validity counts `facts_by_validity` and `stale_facts`. Without it, the command takes no date: `as_of` is null, these two counts are `unavailable` with the reason `no_date_in_question`, and the summary says this. `facts_with_start_date`, `facts_with_end_date` and `facts_without_dates` count the recorded dates in exact mode, with a date and without one.
- `--seconds N` is a time budget for each store. A count without a result has the reason `budget`. To continue, observe that store again with `--db` and a larger budget or none.
- `--digest` reads each store twice more and compares its SHA-256.

Exit codes: 0 for a completed observation, 2 for a usage error, 3 for a store with a partial result or for a requested name without a store, 130 for an interruption. A configured name whose file is absent does not change the code 0 of a run without `--db`; the summary names it.

## Copies of a database

A knowledge base has one database file. `--copies` finds each file that breaks this rule. The command opens each file read-only, writes nothing and removes nothing. The rows of a write-ahead log count. During a long search, stderr names the count of the read files and the present folder every 10 seconds.

- The live files are the files of the scope and each `--path`. `--in DIR` names a folder of the search. Without `--in`, the command searches the project or the checkout.
- `second_name`: a hard link or a symbolic link to a live file.
- `equal_content`: another file with equal bytes.
- `other_content`: another file with the tables of a knowledge base and with a document, a statement or an entity of a live file. A project run file of an earlier version, which holds the complete knowledge base, has this relation.
- The list leaves out the samples `mini-NAME`, the search indexes, the run files with the used rows only, and each database that shares no record with a live file.

`--json` prints this object. `total` counts the rows of `copies`. No limit cuts the list. `not_checked` names each file that the command cannot read, with its reason.

```json
{"format": "kb-stats-copies", "version": 1,
 "live": [{"path": "/kb/pumps.sqlite3", "size_bytes": 98304}],
 "copies": [{"path": "/old/pumps.sqlite3", "size_bytes": 98304, "relation": "equal_content", "live": "/kb/pumps.sqlite3"}],
 "total": 1, "not_checked": []}
```

Exit codes: 0 with and without copies, 2 for a usage error.

## Repeated content of a database

```sh
uv run --offline --no-sync python -B kb/duplicate_content.py FILE.sqlite3
uv run --offline --no-sync python -B kb/duplicate_content.py FILE.sqlite3 --examples all --json
```

The command reads one file. It merges and deletes no record. The first part names each table and index with its rows and bytes, from one read of the pages. An entry of an index counts as a row of the index.

The second part counts the second copies of eight kinds. A second copy holds the same content for the same subject. The same text of another language, of another entity or of another edition does not count. `PARTS` in `kb/duplicate_content.py` holds the statement of each count.

- `label_facts`: label facts that also stand in `kb_meaning_form`.
- `definition_facts` and `definition_columns`: definitions in `kb_fact`, `kb_meaning.definition` and `kb_meaning.definitions`.
- `type_facts`: type facts that repeat `kb_entity.kind`. A type such as `owl:TransitiveProperty` states more than the kind and does not count.
- `passages_of_one_place`: passages with the edition and the locator of another passage, without a text of their own. `texts_of_one_place` counts the different texts of one place. These passages are no second copy.
- `section_texts`: passages that repeat the text of `section_id`.
- `meanings_without_content`: meanings without a definition and without an example.
- `earlier_tables`: tables of an earlier ontology layer beside the present ones. For each one: rows, bytes, repeated rows, and rows with other content.
- `files_of_one_edition`, `digests_of_one_edition` and `facts_of_two_files`: source files of one edition. The files can state different facts, and `facts_of_two_files` counts the equal ones.

`text_bytes` counts the bytes of the repeated text in its table. `row_bytes_calculated` multiplies the rows by the mean bytes of a row with its index entries: it is a calculated value. The third part, `shared`, holds `duplicate_passages`, `duplicate_statements` and `duplicate_documents` with the values of exact mode.

Each count gives 100 examples, `--examples N` gives another number, and `--examples all` gives each one. An example holds the identifier `record`, and `also` with the other places. `examples_total` gives the number of all examples. A count whose table is absent has no value and the reason `no_relation`, and the other counts continue.

Exit codes: 0 with and without repeated content, 2 for a usage error, 3 for a file that the command cannot read completely.

## Scope

The command takes the first scope that exists: the options, the bound project launcher, the `.engineering-skills/data.json` of the current folder, the checkout. The scope holds the canonical names of `kb/mcp-catalog.json`, the names of the configured catalog, the stores that the project discovery finds, and the registered external editions. The command searches no other folder.

`collections` lists each name with its group, its `enabled` state and its store. `enabled` is false when the catalog rules refuse the path or no query adapter reads the format. Two names of one physical file have the same `store`, and the file counts once. `totals` adds files and bytes only. The stores can hold the same record, so the result gives no global record count. Exact mode compares the SHA-256 of the originals of all stores and reports the editions without a digest, whose overlap stays unknown.

A private project store gives counts only when the project authorizes it: the current user owns the file and no other user can read it. Without this permission the result has the reason `denied`.

In a project that [chooses its storage](../kb/RESOURCES.md#choose-the-storage-of-a-project), each row of `collections` holds `copy`: the file or the server collection that gave the counts. A server collection gives the counts `documents`, `editions`, `sections`, `passages`, `statements` and `facts`, and the counts of the pages, the media records and the resources. Each other count has the reason `server_copy`, and the state is `partial`. A collection that no copy answers has the reason `no_copy`. [Choose the storage of a project](../kb/RESOURCES.md#choose-the-storage-of-a-project) describes the file.

`index_leftovers` counts the cache files whose source path is outside the scope. Such a file can belong to another folder.

## Counts

Each count has an entry in `definitions`: the definition, the source relation, the filter and the distinct key. `{name}` in a relation is a table of the store. Each value has a `status` (`exact`, `approximate` or `unavailable`) and the `revision` at which the tool read it. An unavailable value is null and has a reason code; `reasons` explains each code. 0 means that the tool counted 0.

- Storage: database file, journal files, pages, tables, indexes, views, rows of each table, bytes for each use. The internal tables of a full-text index have their own count.
- Sources: works, editions, sections, passages, pages, languages, dates, originals by SHA-256, rights data, figures, media and citations.
- Knowledge: entities, meanings, forms, aliases, facts by origin, rules, premises, exceptions, proofs, resources, procedures, checklists, calculations, competency questions and reviewed decisions.
- Coverage and quality: counts by domain, language, edition, status and validity; records without evidence; empty locators; duplicates; orphan references; contradictions; open findings; extraction states.
- Search: eligible records, records of the word index, full-text records inside the store, vector parts, embeddings for each model and size, missing embeddings, index states.

One text can have several embeddings, and one passage can have several parts. `passages` counts none of them.

An index is `ready` when it holds the state of the present store file, `stale` when the store changed after the build, and `missing` when the cache holds no file. `ratios` gives each coverage with its two counts. `word_index_coverage` excludes the discovery records, because the full-text index of the store serves them. A `stale` index can hold removed records, so its ratio can hide a missing record.

No table of the knowledge bases records source tables, formulas, or the location of an original file. The counts `source_tables`, `formulas`, `accessible_originals`, `missing_originals` and `original_bytes` therefore have the reason `not_recorded`. The catalog has no on/off setting for one store.

A large knowledge base does not prove correct answers. The retrieval and reasoning suites of the benchmark measure the answers.

## Read-only observation

The tool opens each store with SQLite `mode=ro` and `query_only`. Each statement is a separate read. When another process waits to write, the tool stops its statement, waits for the commit and reads again. Other programs can therefore write between two counts.

- The tool compares the header change counter, the schema cookie, the size, the time and the journal files before and after. `proof` holds both states. `unchanged: false` means that some process changed the store during the observation; the tool itself has no write access.
- A changed store gets a second read of the counts of the earlier revision. When the store changes again, the result is `partial` with the reason `changed`, and each count keeps the revision of its read.
- For a store in write-ahead log mode, the tool reads only when SQLite needs no new file beside the store. Otherwise the reason is `journal`.
- An absent, locked, unreadable, damaged or unknown store gives a partial result with a reason. The other stores continue. An unknown schema gives the storage counts only.

The operating system keeps the pages that the tool read in its memory cache. Take cold-cache measurements before the statistics. `cost` gives the elapsed time, the CPU time and the peak memory of the process.

## Result files

Each run writes a new folder `<UTC>-<mode>` with the permissions of the current user only.

- `summary.md`: the readable result. A count with more than 30 groups refers to `statistics.json`.
- `statistics.json`: the complete result with each group.
- `collections.csv`: one row for each collection, count and group.
- `public.json`: the public projection.
- `checksums.sha256`: the digest of each file.

`statistics.json`, `summary.md` and `collections.csv` hold private paths, names and labels. Keep them local.

`public.json` copies the names of `PUBLIC_COUNTS` and `PUBLIC_GROUPS` in `kb/kb_stats.py`, for the canonical collections only. A new count stays out until this list names it. The groups by domain, subject, edition, predicate, issuer and language stay out. A group with a count from 1 to 4 stays out. `suppressed` and `suppressed_groups` give the number of omitted entries and no name.

## Comparison

A comparison gives the net change of each count, the added and removed groups, the change of each coverage in percentage points, the added and removed tables and columns, and the change of the index states. An inventory holds counts, not record keys, so an addition and a removal of the same count cancel each other. A count whose status or definition changed has no difference, and the result names it.

## Library

```python
import kb_stats
result = kb_stats.collect(mode='exact')          # writes no file
public = kb_stats.public_projection(result)
change = kb_stats.compare(old_result, result)
folder = kb_stats.save(result, 'output')
```

Call `collect` from a process that holds no open connection to an observed store. The close of a file drops the SQLite locks of the same process on that file.

A new count needs one `metric(...)` line in `kb/kb_stats_readers.py`. Tests: `tests/test_kb_stats.py`.
