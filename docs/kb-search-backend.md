# SQLite indexed knowledge-base search backend

[Engineering Skills](../README.md) › [Architecture and implementation](../DOCUMENTATION.md#architecture-and-implementation)

Observation date: 2026-12-24.

## Storage and index refresh

The MCP and HTTP catalog servers open canonical SQLite knowledge bases with SQLite URI mode `ro` and `PRAGMA query_only=ON`. The single-database MCP reader uses the same connection helper. The catalog server validates each source and commits that validation before it serves requests. Each request exhausts or closes its SQL cursors and removes its progress handler on success or error. The servers never create or update a knowledge base, change its journal mode, or build a search index.

The completed sidecar uses SQLite `journal_mode=DELETE`, which stores each committed cache generation in one database file. The builder migrates a version 6 cache from WAL by checkpointing and switching to DELETE mode before refreshing records. If an active cache reader prevents that switch or checkpoint, SQLite reports the cache unavailable and the builder stops without changing the source database. The reader accepts only the completed single-file DELETE-mode cache and never opens a mutable cache with `immutable=1`. It therefore opens the cache with SQLite `mode=ro` even when the cache directory denies writes. SQLite transactions keep each refresh coherent: readers see a committed cache generation, while a reader whose canonical source fingerprint changed gets `stale` until refresh commits. The writer does not copy the canonical database or publish a duplicate cache file.

The offline builder reads each source with SQLite `mode=ro` and writes a disposable SQLite FTS5 sidecar. The default sidecar path is `$XDG_CACHE_HOME/engineering-skills/kb-search/<24-hex-source-path-hash>.sqlite3`; when `XDG_CACHE_HOME` is absent, the builder uses `$HOME/.cache/engineering-skills/kb-search/`. Sidecar version 6 stores record IDs, revisions, language and subject filters, searchable text fields, term aliases, common public annotation facets, named and legacy numeric quantities, an FTS5 token index and an FTS5 trigram index. It does not store canonical records, evidence graphs or alias extension values.

Run the builder from the repository root:

```sh
uv run --offline --no-sync python -B kb/search_index.py build --db PATH_TO_KNOWLEDGE_BASE.sqlite3
```

Supply `--index PATH_TO_SIDECAR.sqlite3` to select a sidecar path. The builder compares the source file identity, size, modification time, WAL metadata and SQLite schema version. An unchanged source returns `status=current` without scanning record content. An index of an earlier build of the same source state gets the tables of the written forms only: the builder reads no search document, and the reply has `status=ready` with `changed_documents=0`. The builder marks the sidecar current only when the source fingerprint stays stable through the build. It never writes the source database.

A refresh of an older sidecar reads the changed records only. The builder compares the row times of the source with `search_source_row` and the keys of the source with `search_meta`. It then writes the changed documents, deletes the removed ones, and renews their words in `search_term` and their row times. It stores the tables of the written forms again only when a meaning or a written form changed. The refresh is one transaction, so an interrupted refresh leaves the earlier sidecar. The result has the content of a complete build, with other row numbers. The reply has `read` (`changed records`, `every document` or `no document`) and `documents_read`. This count also holds the records without a row time and the records of the last 60 seconds before the build of the sidecar.

The refresh rests on the row times. When a program changes a row and keeps its `_last_updated_at`, for example with the command `sqlite3`, the refresh and the search with a stale index keep the earlier document, and `status` is `ready` or `current`. The reply names this case in `not_compared`. The argument `--every-document` compares each document of the source with the sidecar and finds such a row:

```sh
uv run --offline --no-sync python -B kb/search_index.py build --db PATH_TO_KNOWLEDGE_BASE.sqlite3 --every-document
```

The builder reads every document in these cases: a sidecar of another version or without `search_source_row`, a source table with rows and without row times, a table that the source no longer has, and changes of more than half of the documents.

A program such as `git` replaces the source with a file of another inode. The row times still prove the unchanged rows, because each write stores a time with parts of a second. In such a file, the builder reads each row again whose time has no part of a second.

The server checks the sidecar version and source fingerprint before an indexed search. A stale sidecar of the same file answers together with the changed records, see "Search with a stale index". A missing or unavailable sidecar starts a read-only scan for ordinary lexical search. Structured `annotation_filters` require sidecar version 6 and return an incomplete source state with no fallback matches when the sidecar is missing or unavailable. The source response keeps `index=bounded-readonly-fallback` for ordinary lexical queries and adds `index_cause=missing`, `index_cause=stale` or `index_cause=unavailable`, with a reason naming that cause. The scan returns every match that it finds before the request deadline. At the deadline it returns the rows found so far with an incomplete state. Kind filters skip unrelated record scans, and subject mappings load only when a requested kind needs them. A sidecar version change makes existing indexes stale until the explicit offline builder refreshes them. The server does not silently return an empty result after an index error.

## Compact index format

The builder writes one of two formats. `--format full` is sidecar version 6 and the default of a new sidecar. `--format compact` is sidecar version 7. Without the argument, a sidecar keeps its format. The server reads both. A change of the format builds a new file beside the present sidecar, and the present sidecar answers until the new file replaces it. The lock file `<sidecar>.lock` lets one build at a time change the format. A second build waits, and then refreshes the new file.

```sh
uv run --offline --no-sync python -B kb/search_index.py build --db PATH_TO_KNOWLEDGE_BASE.sqlite3 --format compact
```

The compact format has two differences:

- `search_parts` holds the runs of three characters of the distinct words. The full format holds these runs, and a second copy of each text, in `search_tri`. For a `substring` or a `wildcard` query, the words give the documents that can match, and the text of each one proves the match. The program then calculates the `bm25` score of the full format from the texts.
- `search_alias` holds the written forms of each entity one time. The full format holds them again for each fact of the entity. An `exact` query reads the facts of the entity from the source.

Each record keeps its document in the compact format, also a fact with names only. Without these documents, `bm25`, the counts of `search_term` and the results of the common words change.

On a knowledge base of 1.1 GB with 119,079 documents, the full format has 480,714,752 bytes and the compact format 164,212,736 bytes. 384 questions in the modes `auto`, `phrase`, `prefix`, `substring`, `wildcard`, `typo`, `exact` and `question` gave equal matches in an equal order. The score of a `substring` or a `wildcard` match can differ in its last digit. The mean time of a `substring` query was 81 ms in the full format and 147 ms in the compact format, and of a `wildcard` query 78 ms and 148 ms. A part of a word that stands in more than a third of the documents reads the text of every document.

## Search with a stale index

A source file changes after the build. The server then reads the records with a `_last_updated_at` after the build time minus 60 seconds, the records without this time, the new keys and the removed keys. The sidecar table `search_source_row` holds the row times of the build. A record whose rows have another time or another count is a changed record too, for example after `update-kbs` writes a row with the time of the package, or after the removal of an alias. It puts the changed records in an FTS5 index in memory and keeps this index until the file changes again. A query searches the sidecar without the changed and removed records, and the index in memory. The index in memory has no trigrams: a `substring` or `wildcard` query scans the changed records. The source state is `index=stale-with-changes` with `index_cause=stale` and `changed_records`, and the reply is complete. Readers can finish a search after the cache replaces the index. The server closes the SQLite connection when the last reference to the old index goes away, or at shutdown.

The scan replaces this path in three cases: another file has the path of the source, more than 20,000 records changed, or the sidecar has another version. A sidecar of an earlier build has no `search_source_row`. With this sidecar, a removed alias, subject label or written form, and a row that was written with an earlier time, stay as they were until the next build, and `reason` states this. All requests of one process share the index in memory, and one request at a time reads it.

A knowledge base of 1.1 GB with 117,000 records and 9,131 changed records gave these times: 4.6 seconds for the index in memory after each change of the file, then 0.002 to 0.12 seconds for a query. The scan took 5 to 6 seconds for each query and reached 30 seconds with `typo`. 193 queries of seven modes and of the question search gave the same 277,085 matches as an index without a stale part.

## Values kept between calls

The server process keeps values that need a full read of a table. `kb/file_cache.py` stores such a value for one database file until the device, inode, size or times of the file or of its write-ahead log change. A connection with an open write transaction and a database in memory get no stored value.

The page search adds the other written forms of a term. The sidecar tables `search_form_meanings` and `search_entity_meanings` hold the meaning IDs of each written form and of each entity, with the words of the form in the comparison form of the page search. A search reads only the rows of its term there. `meanings` also reads the names with the same beginning when the term holds a letter of a script without spaces, because these names keep a sound mark that the comparison of the texts drops (`form_meanings` in `kb/search_index.py`). The state row `names` holds the source state of these tables. Without this row, with another source state and with an open write transaction, `kb/discovery.py` reads the source tables one time for each process and state of the file, and gives the same forms.

This reading of the source tables gets half of the time that is left for the source. When it needs more, the reply keeps the pages with the typed words, `outcome` is `incomplete`, and `reason` states that pages with only another written form are absent. The next search of the same process continues the reading after the last row that it gave, while the source file stays the same. Another process, a changed file and an open write transaction start the reading again.

A record with more than 1,000,000 characters is a file and no page. The search does not read its text for the role of a contents page or an index page. The record stays in the result, its place uses no role, and `page_role_missing` in the record gives the number of its characters. The argument `role_text` of `search_kbs` sets another limit, and 0 reads each record. `search_discoveries` and `page_roles` in `kb/discovery.py` take the same limit. A compact reference keeps `page_role` and `page_role_missing`.

An invented source with 300,000 written forms, 100,000 meanings and one record of 20 million characters gave these processor times on an Apple M4 for the first search of a process: 9.8 to 11.6 seconds without the tables and with the role of the long record, and 2.4 to 2.5 seconds now. The tables added 28 MiB to a sidecar of 28 MiB. The builder needed 7 seconds of processor time for them.

A call opens and checks the files that it names in `kb`, `sources` or `aliases`, in both details. It also opens each alias of the same file. A call without a name opens each file, and so does a call that names a file with private records, because a private record can point to a resource of another file. `list_kbs` without `detail` opens each file. A file stays open for the later calls of the process.

The first call for a file runs the full SQLite file check, except when a stored check of the same file exists. The device number differs after a restart, so it asks for no new check. When inode, size and modification time are equal and only the inode change time differs, each call of the knowledge server (`kb/resources.py mcp`) answers at once, and `FileChecks` runs one full check beside the answers. A one-time command and the local browser server run this check before their first answer (argument `beside` of `checked_capabilities`). A new right or a new name moves the change time. A write whose program then sets the modification time back moves it too, and this check finds the damage: the next call gets the refusal. A server stores no check, so each new process repeats this check until one of the commands below stores a check of the present file. When the stored check belongs to an earlier content of the file with the same inode, a call that sets a time limit answers beside the new check. `kb/search_index.py build`, `kb/ontology.py load` and `reason`, and `kb/ingest_loop.py` run this check one time at their end and store the passed result in `$XDG_CACHE_HOME/engineering-skills/kb-checks` (default `~/.cache`). The reply key `file_checked` is true when the store holds a passed check of the file. A check that fails, or a cache folder without write access, gives `false` and one line on stderr, and the loaded records stay. When a file with a passed check changes and keeps its inode, `FileChecks` in `kb/mcp_catalog.py` runs the next full check on one thread beside the answers, and the call checks the schema only. A failed check refuses the next call with its reason. The call after that refusal runs the full check again.

A call of a server process waits for the first check of a file, except a search with a time limit. This search waits until 6 seconds before its limit, or until half of a limit below 12 seconds. The check then continues beside the answers. Its source state has the outcome `incomplete` and the index `file-check-running`, `reason` names the step and the seconds, and the reply has no `page.snapshot`. The other sources of the call answer. A file without a stored check gives no answer before its check passed. Two cases answer beside the running check: a call of the knowledge server for a file with another change time only, and a call with a time limit for a file whose stored check belongs to an earlier content of the same inode. After a failed check, no call of the process answers until a new check passes. The same call later uses the finished check, `time_limit: 0` waits for the end, and `kb/search_index.py build --db FILE` stores the check for each later process. A one-time command, for example `eng_sk recall`, waits without a limit, because its process ends with the reply. Such a command refuses a damaged file in each process.

The same commands store two further results beside the file check, so that a new process does not compute them again. `<file>.seal.json` holds the passed check of the reviewed resources (`verify_common` in `kb/resource_store.py`: the digest of the reviewed rows and their references). `<file>.rules` holds the general rules of the file (`general_rules` in `kb/rule_search.py`). Each one holds the stamp of the database file and of its write-ahead log, and a version number of the code. The check of the reviewed resources also compares the inode change time, which no program can set. Another stamp, another version, a damaged or an absent file make the call compute the result as before. A failed check stores nothing, and an answer of a server writes no file. Run `kb/search_index.py build --db FILE` one time after an update of the package: on a current word index it only adds the absent parts.

Processor times on an Apple M4 for a new process, with a software engineering knowledge base of 1.1 GB: the first `list_kbs` with `detail: "references"` needed 2.0 to 2.3 s before and 0.15 s with the stored results. The first search needed 4.3 s before and 2.8 to 3.6 s with the stored results and a new word index. The elapsed time follows the load of the computer, and the processor time does too. With the stored results, the first search of five new processes needed 1.2 to 2.2 s of processor time at a load of 15 to 20, and single runs at a load near 40 needed 3.5 to 4.0 s. Compare two versions at the same load, or compare the count of instructions (`/usr/bin/time -l` on macOS).

The server raises the thresholds of the Python collector for cycles (`COLLECTOR_THRESHOLDS` in `kb/mcp_catalog.py`). A search of 200,000 records builds that many tuples, and the default thresholds read them again many times. The collector stays on.

## Update of the package while a server runs

`kb/resources.py mcp` loads the modules of its calls (`CALL_MODULES` in `kb/mcp_catalog.py`) before it reads the first request. A later change of a module file changes no running server. A module that does not load refuses only the calls that need it, with the error.

A refusal names the argument with its value, or the file. A package file has its path relative to the package, and a project file its path relative to the project. Another file has its name only. The text holds no host path. After a `KeyError` or a `TypeError` the reply names the tool, and the error output of the server holds the exception and its place.

`PackageFiles` in `kb/resource_mcp.py` keeps the size and the change time of the package files at the start. When a call fails and package files changed, the error text names their count, the first names relative to the package, and the next step: start the server again, or connect the client again. The comparison runs after a failure only, so it refuses no call that works. A stated refusal, for example an unknown alias, keeps its text. Each other error of a call gives an error reply with its type and its text, and the connection stays open. A request with too many nested lists, and a line that is no UTF-8 text, get the JSON-RPC error `-32700`. A request can hold one half of a surrogate pair as a JSON escape. A reply that repeats this text writes each character outside ASCII as a JSON escape, because the half has no UTF-8 form. The traceback goes to stderr.

`uv run --offline --no-sync python -B benchmarks/knowledge_replies.py` shows these replies with invented records in a disposable folder.

## Search request fields

One search serves each call of `search_kbs`, with `page_size` and without it, so each filter and each mode has the same effect in both. A call without `page_size` returns 1,000 matches with all their links, or 100 with `detail: "references"`. `page_size` sets another count with no upper limit, and 0 returns every match. `offset` has no upper limit. The response includes `page.offset`, `page.page_size`, `page.total`, `page.has_more`, `page.next_offset` and `page.snapshot`. Callers pass `page.next_offset` as `offset` and `page.snapshot` as `snapshot` on the next request. `page.order` is `checked` for a request with a snapshot. It is `not checked`, with `page.order_reason`, for an offset without a snapshot: a change of a source can then repeat or leave out a match.

`time_limit` gives the seconds for the search of the sources, and 0 means no limit. The default is 30 seconds. A call with a `sources` list and without `page_size` has no default limit. When a call selects several sources, each one gets 6 seconds, or an equal part of a larger `time_limit`. The records and links of the page then have 10 seconds of their own. A source that reaches the limit keeps its matches and its state names their count and the query without a limit.

The records of a provider edition follow the matches of the local sources, and `page.total` counts them. A call with `page_size` and without `sources` searches the catalog aliases only, and `skipped` names each provider with the reason. The read of an edition stops at the time limit or at a cancellation. Its state is then `incomplete` with `read_units`, the count of pages or triples that it read. A `subject` filter leaves out the page records, which hold no subject, and the state says this.

The server orders all matches before it reads one page. The union of the pages is the complete set of the matches, each match stands on one page, and `page.total` stays equal while the snapshot holds. The server keeps the order of the last queries in memory, so the next page needs no new search. A change of a source file, of the index file or of the vectors needs a new snapshot. A page has no snapshot when a source reached a time limit, was cancelled, changed or is unavailable. A part that a mode does not support, for example `typo` for pages of documents, gives the outcome `incomplete` with its reason, and the pages continue.

Callers can filter with `sources` (catalog aliases), `kind` (one record kind), `kinds` (an array), `language` (a BCP 47 language tag), `subject` (a subject ID or indexed subject label), and `annotation_filters`. Annotation filter keys are `quantity_name`, `unit`, `minimum`, `maximum`, `status`, `verification_status`, `figure_role`, `figure_type`, `axis`, `source_scope`, `evidence_role` and `unresolved`. Numeric bounds require an explicit case-sensitive unit. Bounds and quantity status apply to one stored quantity row. Top-level fact verification status is independent. A legacy `numbers` value enters the numeric index only with an explicit top-level unit and keeps an empty quantity name. Empty `term` enables a filter-only search. Structured filters apply to fact records; mixed discovery, media or private requests report unsupported paths as incomplete. The sidecar indexes `statement`, `passage`, `fact`, `resource` and `media` records. Fact aliases include lexical forms for subject and object entities. Media documents include metadata and segment text. Authorized `private` records use a literal substring scan up to the request deadline, reported as `index=bounded-private-scan`; the server hydrates stored references only for returned page entries. Private records do not use FTS5 modes, language or subject filters. The server intersects requested kinds with record kinds supported by each source.

The `mode` field accepts:

- `auto`: ordered word rules, see "Word rules". A query surrounded by quotes uses phrase matching.
- `hybrid` and `semantic`: see `docs/kb-vector-search.md`. A query of three words or more without a mode uses `hybrid` when the operator turned vector search on. A source with its own model in `kb.json` uses it for each query without a mode, except for one or two words in quotation marks. `vector_limit` sets the count of the nearest records that the vectors of one source give; the default is 500,000. `vector_models` names further vector models for one call, and the server joins their orders.
- `exact`: match an exact record identifier or authored term alias.
- `phrase`: match the ordered phrase.
- `prefix`: match query-token prefixes.
- `substring`: match indexed three-character substrings. A shorter term scans the stored text of the index.
- `wildcard`: apply `*` and `?` within terms after the trigram index narrows candidates. A pattern without a run of three literal characters scans the stored text of the index.
- `typo`: find vocabulary terms within one edit for query words up to five characters and within two edits for longer query words, then rank document candidates with BM25. The search covers the whole vocabulary and keeps every term with the smallest distance. It reads the sorted terms and passes over each beginning that is too far from the query word (`near_terms` in `kb/search_index.py`): in a vocabulary of 14 million terms, a word took 0.02 to 0.7 seconds. Loose matching can return false positives. With the search index ready, this mode also searches the corrected words of "Corrected words" in the page records.

### Corrected words

The modes `auto`, `hybrid` and `typo` correct a word that no configured source holds. `corrected_words` in `kb/search_recovery.py` takes a word of four letters or more that stands in no indexed record, in no page record and at the beginning of no indexed word. It uses the nearest word of the word index: one edit for a word of four or five letters, two edits for a longer word. The word in the most records wins between two words of the same distance. When no record holds each corrected word, a second step also corrects a stored word whose nearest word stands in at least twice as many records as the typed word has records and pages. A stored word can be the intended one, so the records that hold it stay before the matches of this second step. A text with a quotation mark, a search that finds each typed word, and the other modes get no correction.

A word that one searched source holds gets no correction in the other sources, so the matches of the other sources stay in their places. The search asks each other source of the request: the word index and the page records of a file, the records of a file without a ready index, the private records, the local edition of a provider, and the collection of a server. A source that gives no complete answer in the time of the step stops the correction, and `corrected.reason` names the source and the word. The other configured local sources answer through their word index (`spelled` in `kb/search_recovery.py`). This step reads the index files only, opens no other knowledge base, and stops at the first source that holds the word. Such a word stays as typed: `absent_words` states that no searched record holds it and names the similar word with its count. The mode `typo` asks for similar words, so it leaves this step out. A source without an index of the present version gives no answer. A word that another configured source holds as a typing error gets the correction, and `typing_error_in` of `absent_words` names this source. Two conditions make a stored word a typing error (`typing_error` in `kb/search_recovery.py`). First, the first and the last letter are equal, and one inner letter is added, left out or exchanged with the next one, or the consonants without their doubles are equal: `managment`, `refered` and `maintainance` are examples. Second, the word indexes of the configured sources hold the similar word in 10 times more records. A small count alone is no sign, because a rare word also has a small count: `valve` keeps its spelling beside `value`. A typing error of another form, for example `independend` in a source that holds this form, stays as typed, and the call of the suggestion gives the records of the similar word.

The matches that hold each corrected word come first, and each match of the typed text stays after them. `match_explanation.corrected` of a match gives the corrected text. `corrected` in the state of the source gives `typed`, `searched`, `words` (the used word of each typed word), `alternatives` (other words of the same distance) and `matches`. A correction without a record has `matches` 0 and changes no match. When each match of a reply holds a corrected word, the first page also has `recovery`: it names what each source lacks for the typed words. The mode `typo` gives no `recovery` beside matches. `eng_sk recall --source knowledge` names the corrected text in the reason of each such reference. The comparison of the words uses at most a quarter of the time that the source has left. `corrected.reason` states an interruption, and the reply then has no snapshot. A source without a ready search index, a word that stands in page records only, and a collection of a server get no correction.

`uv run --offline --no-sync python -B benchmarks/search_replies.py` shows a corrected search, the text of each reference and two refusals with invented records. `benchmarks/clear_search.py` shows an absent word, a named record first, short related rules, the causes of an empty search, `word_coverage` and the page of a list.


SQLite FTS5 computes BM25 over all indexed record kinds in each source. It weights identifiers 8, titles 5, body text 1, aliases 6 and subjects 4. Lower SQLite BM25 values rank first within a source. Pages of documents (`discovery`) have an index in the source file with its own BM25 scale. The server joins the two lists of a source by their ranks: each list adds `1/(60+rank)` for a record (`joined_points` in `kb/catalog_ranking.py`). A contents page or an index page of a document gets a quarter of its points. The server compares no BM25 magnitudes of separate indexes. Sources alternate by the rank in each source. "Order of the matches" gives the order inside one source. At one rank, the sources stand in the order of their points and their alias. Each returned result includes `bm25`, `rank_score` and `match_explanation` with the query mode, matched fields, ranking method and source-local rank.

### Order of the matches

`Ranking` in `kb/catalog_search.py` orders the matches of one source by these levels:

1. The count of the exact quantities of the request ("Numbers and units" gives the rule).
2. One record that the request names. The name of the record or its complete text equals the request, without case and diacritics. A fact about the named subject, a statement, a passage and a resource come before a fact with another name and before a figure. Among several named records, the one with the most points takes the place.
3. The joined points of the two lists, and of the vectors when the user turned them on.
4. At equal points, another record that the request names.
5. At equal points, the record that holds the greater share of the request words. A rare word has a greater weight, a question word has none, and a figure has the share 0. The server reads the texts of the tied matches of the asked pages only.
6. The record kind, the identifier and the revision.

`match_explanation.request` states `name equals the request` or `text equals the request` for each named record. The names come from the word index and the texts from the source (`named_records`). Without a ready index, the levels 2, 4 and 5 stay empty for the records. The comparison of the names uses at most half of the time that remains for the source. When it stops, the state holds `name-order-incomplete`, the outcome is `incomplete`, and the matches keep the other levels.

The `search_autocomplete` tool accepts `term`, optional `sources`, `limit` (no upper limit) and `offset`. It returns vocabulary-prefix suggestions, the state of each source index, and `page` with `total` and `next_offset`. `documents` adds the counts of the sources. If the sidecar is unavailable, the tool uses the source's term-alias table for bounded fallback suggestions.

## Word rules

The mode `auto` applies these rules in this order. A record keeps the first rule that it satisfies, and the records of an earlier rule come first:

1. `all typed words`: the record holds each word of the query.
2. `all subject words`: the record holds each word that names a subject. Words such as `how` or `comment` name none. This rule runs when the query holds such a word.
3. `word beginnings`: the record holds, for each subject word of three letters or more, a word that begins with it. `requirement` finds `requirements`. A word that ends in `s` also matches its form without the last letter or the last two letters, when four letters remain: `requirements` finds `requirement`. A unit symbol and a word that ends in a digit stay whole words.
4. `any subject word`: the record holds one of the subject words. This rule runs only when no earlier rule gives a record.
5. `beginning of any subject word`: the record holds a word that rule 3 accepts for one of the subject words. `bearing zirconium` finds `bearings`. This rule runs only when no earlier rule gives a record.

When rule 4 or rule 5 does not run, `subject_words_omitted` of the source state names the subject words when a record outside the result holds one of them or a word that begins with one of them.

Rules 4 and 5, and the search for a question, join the words with OR. A word selects no record alone when more than 100,000 records hold it and more than ten times as many records hold it as the rarest subject word that the index holds. `COMMON_DOCUMENTS` and `COMMON_RATIO` in `kb/search_index.py` hold the two values. Such a word still counts in the score, so the order of the matches stays. The source state then gives `common_words` with the count of records of each word, `count_is_minimum: true`, and an `action`. The argument `common_documents` of `search_kbs` sets another count in the place of 100,000, and 0 gives every match with the complete count. A search with the common word alone gives each of its records. When each word is common, each word selects its records. The same holds when no record of the filters (`language`, `kinds`, `subject`) holds one of the rarer words: the reply then has the complete count and no `common_words`. A word that the request repeats, for example in `end to end test`, counts again in `bm25` of the rule with all typed words, with a ready and with a stale index.

For a list of word matches that no other list joins, the first call reads the row number and the score of each match (`Counted` in `kb/search_index.py`, 16 bytes for each match) and the identity of the first 1,000 matches (`FIRST_MATCHES` in `kb/catalog_search.py`), or of all matches of a longer page. This holds for each word rule, also for a question. The count is the count of all matches. The process keeps the row numbers and the scores with the ranking. A page after the known matches reads the identity of two times as many matches, and it reads no match of the word index again. A record that the request names comes first, also from a place after these matches.

The lists `facts`, `passages`, `statements` and `private_records` continue after the key of the last row of the earlier page. The process keeps this key and the count for one state of the file. A call with another `offset` reads the keys before its page. `offset` keeps its meaning, so each earlier `next_call` stays valid. The browser lists of media and resources and the list of media have an order that no index gives. Their first page reads its rows in this order. The first call with an `offset` reads the keys of the complete list one time, and the process keeps them until the file changes (`ordered_rows` in `kb/file_cache.py`, at most 200,000 keys for the lists of one file, and one longer list). A list of `facts` with a term reads the written forms one time for all its pages. `meanings` takes its candidates from the word index, and compares each written form when no index is ready. The pages of `meanings` keep `OFFSET`: one written form had at most 84 meanings in the measured databases, and a page took 5,100 steps. The search of resources keeps `OFFSET` too, because one resource can stand in several rows: a page of 2,844 resources took at most 103,200 steps.

Pages of documents have their own rules: `record or source ID`, `typed text`, `other written form`, `subject words together`, `part of a word`, `any subject word` and `beginning of any subject word`. `any subject word` runs when the earlier rules give fewer than 10 pages, and `beginning of any subject word` when they give none.

`words` in the state of a source gives each rule that ran with its count of records, also in the compact reply. `match_explanation.words` gives the rule of one match. A query with a quotation mark inside and a query without a subject word use the first rule only.

A request without a term gives every record that its filters select, with an index and without one.

The search of a local provider edition compares the text only. `filters_not_applied` of its state names the arguments without an effect, for example `kinds` or `language`.

A source without a usable index gives the same records with the same rules. The server then reads the search documents of the source itself. In its state, `reason` gives the cause of an incomplete part first, and then the state of the index.

The filter `language` compares without case and takes the regions of a language: `en` also finds `en-US`. A record without a recorded language does not match, `language_unknown` of the source state counts these records, and the language `und` selects them. The filter `subject` ignores case and accents, and reads `%` and `_` as text. The filter `annotation_filters.unresolved` selects among the facts that record `unresolved` or `verification_status`.

### Words that a match holds

A request with three subject words or more can have only matches with a part of these words. The page then has `word_coverage` before `matches`: `asked` counts the subject words, `held` gives the greatest count of them in one match of the page, and `text` states both. `match_explanation.words_held` names the words of each match. A word counts when a word of the text begins with it. A word in a script without spaces, for example Chinese, Japanese or Thai, counts at each place of the text. The statement changes no order. A page with a match of each word, or with a corrected match, has no `word_coverage`.

## General rules beside the found records

A word search gives the records that hold the words of the question. The rule that applies to such a record can lack these words. The replies of `search_kbs`, `statements`, `passages` and `facts` therefore hold `related_rules` beside the matches. The matches keep their set and their order. The list tools add the key for a call with `term` and a result.

The candidates are the active rows of `kb_inference_rule` of the kinds `case` and `kb` with their exceptions, the statements of the kinds `requirement`, `recommendation` and `definition`, and the statements of a document whose title names rules, for example `Rules for ...`, `... policy` or `... Richtlinie`. A rule among the matches of the page stands there only.

`relation` gives the relation of a rule with a found record, and `reason` states it with the record. The rules come in this order:

1. `stored link`: a row of `statement_relationship` connects both, in one of the two directions.
2. `term of the pattern`: the pattern of the rule reads the subject, the predicate or the object of a found fact. Predicates of `rdf`, `rdfs`, `owl`, `kb`, `dcterms`, `skos` and `prov` give no relation.
3. `one passage`: both come from one passage.
4. `shared words`: both texts hold two neighbouring words that name a subject. A pair with a word of the question comes first, and then the pairs that few rules hold.
5. `word of the title`: the title of the rule document holds a subject word of the record.
6. `one word`: the text of the rule holds a subject word of the record. This relation counts only when no rule has another relation.

A shared word shows that both texts name one subject. It does not show that the rule applies, and `text` of the reply says this. Each row has the text of the rule, its source, edition, locator, passage or statement ID, its known dates, `record` (the found record) and `related_records` (the count of found records with the relation). `further_rules_of_document` counts the rules of the same document that have no relation, and `text` names these documents.

`related_limit` sets the count of the rows, and 0 gives each one. The default is 50, and 10 for `search_kbs` with `detail: "references"`. Without `related_limit`, such a compact reply gives short rows (`short_rule` in `kb/rule_search.py`): the identity, `relation`, the first 160 characters of the text, `text_total` for a longer text, `obligation` (the strongest obligation word outside a condition such as `if ... ,`, and the word of the source when the text names it; the month May is no obligation word), `exceptions_total` and the stored dates. `related_rules.complete_call` gives the complete rows of the same rules. A call with `related_limit` gives complete rows. `related_rules.page` gives `total`, the counts by relation and `next_offset` for the argument `related_offset`. In a compact reply with further rules, `page.next_call` holds the tool and the arguments of the call that gives the rules after this page: the same request with `related_offset`, the snapshot and `related_limit` 0. A compact reply shows as many rows as its size limit leaves place for beside its references. It keeps place for one rule, so `next_offset` leads to each rule, and `page.next_offset` leads to the references that this place takes. When the size limit has no place for the next rule, `has_more` is true, `next_offset` is null, and `text` names the argument `reply_bytes`.

`information` is `INCOMPLETE` and `gaps` gives the reason in these cases: the time limit or an error ended the comparison, the file lacks a part of the schema, a rule holds an unreadable pattern, or a statement has no recorded kind and the title of its document names no rules. A reply without a rule then says that the comparison gave none, and it does not say that no rule exists.

## Result without a match

A request without a match shows that the stored records do not hold the typed text. It does not show what a publication contains. `search_kbs`, `statements`, `passages`, `facts`, `meanings` and `eng_sk recall` with the source `knowledge` then hold the key `recovery`. `search_kbs` and `eng_sk recall` hold it also when each match is a link between two concepts, because such a match gives no record about the term. The comparison reads the matches of every page, so each page of such a request holds the key. `kb/search_recovery.py` holds the code. A request with another match has no key `recovery`.

`recovery.causes` gives each cause with its source in `kb` and its `reason`:

- `unsupported-argument`: the source does not support an argument or a record kind of the request.
- `catalogue-unavailable`: the source did not open.
- `ranking-miss`: the source holds records that a step of the recovery found.
- `indexing-incomplete`: a time limit, a cancellation, an absent part of an index, or passages without a stored text, with their `count`.
- `original-absent`: the source names a failed document without a file digest.
- `extraction-failed`: the source has the original, and the text of the document or of some pages is absent. `pages_without_text` counts these pages.
- `insufficient-evidence`: each step completed and found no record, with the filters of the request and without them, and the source has no other cause.

`original-absent` and `extraction-failed` list the `documents` with their states and the call of `discovery_record`, and `total` counts them. The server reads the recorded states. It opens no original file. `search_kbs` with `detail: "references"` gives `count`, `action` and `next_call` for each of these causes in place of the documents (`counted_causes`). `next_call` sets `recovery_limit` and returns the documents. A request with `recovery_limit`, `recovery_offset`, `source_id` or `edition_id` gets the documents at once.

`recovery.steps` gives each step with its search texts and its count of records. `already_found` counts the records that an earlier step or the request found:

1. `written forms`: the other stored forms of the entity of the term, or of a run of its words, and the other aliases of the same statement.
2. `other filters`: the typed text without the filters and the mode of the request, and then each form of the step `written forms` without the filters. A list tool compares the whole text, so this step searches the words of the text, and each form, in every record kind.
3. `original passages`: the passages of the stored occurrences and of the definitions of the entity.
4. `linked concepts`: the forms of each entity that one stored fact connects with an entity of the term, with the filters and then without them. The links are `skos:broader`, `skos:narrower`, `skos:related`, the `skos` matches, `rdfs:subClassOf`, `owl:equivalentClass` and `owl:sameAs`. The step follows one link and no chain.

A record that only a search without the filters finds names the form and the removed filters in `basis`. Read the record before you use it: its language, kind or source differs from the request, or the file does not state it.

`recovery.records` gives each found record one time, with `step`, `basis` (the form or the link), `limit` and `expand`. A recovered record is no match, and `matches` and `page.total` do not count it. A record of a linked concept has `link` with the stored fact and its known dates. `limit` then says that no stored record extends the record to the asked concept.

`recovery_limit` sets the count of the records and of the documents of each cause. The default is 1000, and 0 gives each one. `recovery.page.next_offset` and `next_offset` of a cause give the value for `recovery_offset`. The recovery uses the time that the request has left, at most 10 seconds without `time_limit`. Each step takes at most half of the time that is left, and `linked concepts` runs last with the rest. When its time ends, the step has a `reason`, `terms_total` counts all of its search texts, and `information` is `INCOMPLETE`. The request with one source and `time_limit` 0 has no time limit. `earlier_work` gives the command that searches the earlier tasks and the documents of the project. For a text of more than 4096 characters the command is `eng_sk recall -`: supply the text on the standard input.

A compact reply (`detail: "references"`) keeps the size limit of `reply_bytes`. It shows as many records, documents and search texts as the limit leaves place for, and `terms_total` counts the texts of a shortened step. A smaller limit leaves the causes with their counts and without `reason` and `steps`, then the counts of the records only, and then the text of `shortened` only. `shortened` names the argument `reply_bytes`. When the limit has no place for this text, the reply has no key `recovery` and gives `outcome: incomplete`. The source states still report their search coverage. When space permits, `recovery_omitted` identifies the missing part. Repeat the same query with a larger `reply_bytes` to read the recovery. A list without a place for one row has no `next_offset`: set a larger `reply_bytes`.

A source that holds none of the requested record kinds has the state `kind-unsupported` with `kinds_not_supported`, and its outcome is `incomplete`.

The recovery needs a stored form or a stored link. It translates no text. Try it with invented records: `uv run --offline --no-sync python -B benchmarks/empty_search.py`.

## Quantities, sound marks and long terms

A request can hold a quantity, for example `7 MΩ`, `2.4 bar` or `-20 °C`. The word index ignores case, signs and decimal marks. The server then reads the source text of the matches that can hold the number and the unit. It accepts each spelling of a unit, for example `MΩ`, `Mohm` and `MOhm`, `µF` and `uF`, `N·m` and `Nm`, `mm²` and `mm^2`, `°C` and `degC`:

- A match with the exact number and the exact unit comes first, over all sources. The other matches follow in their usual order. No match leaves the result, and `page.total` stays.
- A match with the asked number and the unit in another case gets a sentence in `match_explanation.warnings`. The sentence names both units: `mΩ (milliohm)` and `MΩ (megaohm)`. A unit symbol without a number, for example `MΩ range`, gets the same check when another case is also a unit.
- `match_explanation.quantities` gives `symbol`, `name` and `text` for the quantities of a fact, also from its annotations. It is a reading of the text. `record` keeps the wording of the source.
- `2-4 bar` is a range. It is no `2.4 bar` and no `4 bar`. `1,250 kg` counts as 1.25 and as 1250.
- `Ω` has the code points U+03A9 and U+2126, and `µ` has U+00B5 and U+03BC. The search and the filter `annotation_filters.unit` read both. The case stays exact.
- The search converts no unit: `5 kV` does not match `5000 V`.

`kb/catalog_ranking.py` holds the names of the units. A lowercase word can be a unit symbol: the text `5 a day` gets a warning for the request `5 A`. The word index keeps `7MΩ` as one word. With a ready index, the requests `7 MΩ` and `7MΩ` do not find the records of each other, and the outcome is `complete`. Search both spellings. The index joins no digits of two scripts: `7 MΩ` does not find `٧ MΩ`.

Kana, Thai, Lao, Burmese, Khmer and Chinese text has no space between two words, and a Korean compound has none. For a term in one of these scripts, `auto` adds the records that hold the term inside a longer run. The word index removes the sound marks of kana, and some marks of Thai, Lao, Burmese and Khmer, so `ガス` also finds `カス`. The record with the typed marks comes first.

The step that reads the source text uses at most half of the time that remains for the source. When it stops, the state holds `exact-order-incomplete`, the outcome is `incomplete`, and the matches keep their usual order.

A term has no length limit. In a knowledge base of 1.1 GB, a text of 4,000 characters took 9 seconds. A text of 40,000 characters took the 30 seconds of the deadline and 1.4 GB of memory, and gave no match. The state then says `search deadline reached`. Search a long text in parts.

## List tools and exact reads

The tools `statements`, `passages`, `facts`, `meanings` and `private_records` return `page` beside `result`. The `page` object contains `offset`, `limit`, `total`, `has_more` and `next_offset`. The `facts` and `meanings` queries use a default time limit of 30 s. The `time_limit` argument sets the limit in seconds, and `0` removes the limit. The query adds details to the first batch of up to 10 rows before checking the time limit again.

SQLite applies the list time limit during list scans. On PostgreSQL, the list checks this limit between batches of row details. The PostgreSQL profile setting `statement_seconds` limits each SQL statement, including when a caller uses `time_limit=0`. The PostgreSQL entry in `databases` describes this scope in `time_limit_scope`.

When a query reaches the time limit, the reply includes `incomplete` and `page.next_call`. The `incomplete` message counts the rows in the reply and includes the total when the query knows it. For example, “The query reached the 10 s time limit. This page contains 3 of 40 rows.” The `page.total` field holds `null` when the query lacks a total. A complete fact or meaning ID places its record first. If text comparison takes all the query time, the lookup can return the record whose ID or written form matches `term`. In that case `page.next_call` retries the same offset with `time_limit=0`.

The tools `statements`, `passages` and `private_records` return every row when the caller omits `limit` or supplies `0`. The `facts` and `meanings` queries use a default limit of 1,000 rows. The default `facts` page returns the longest prefix of complete facts that fits the compact reply target. After the query returns a prefix, the `page.next_call` argument `offset` identifies the next fact. If one fact alone exceeds the target, the reply includes the complete fact and identifies it in `oversized_fact`. An explicit `limit` sets the requested row count, and `0` requests every row. The tools and the media search compare texts in the form of the search index, so case and accents make no difference.

`record_sha256` stands in each search match, in each compact reference and in each exact read that names `source_revision`. It is the digest of the stored content of the record with its section and edition. A copy of the file, another file time and a change of another record leave it equal. `source_revision` is a token of the file state and changes with each of them.

`record_state` stands beside `record_sha256` when other rows of the file state something on the validity of the record. `superseded_by` gives the statements that supersede its statement. `replaced_by_editions` gives the IDs of the later editions of its source. `edition_applicable_from` and `edition_applicable_until` give the dates of its edition. A record without such a row has no `record_state`. `record_sha256` does not cover these rows.

`passage_source` reads the table `source_passage` for an ID that `src_source_passage` does not hold, and names it in `stored_in`. The rules of an earlier builder cite this table. In the forms of an entity object, `evidence` is null for a form without a source of its own. `meaning_evidence` then gives the passage of the meaning, which can hold another written form.

A statement, a passage or a fact of an edition with a row in `edition_successor` has `replaced_by_editions`: the ID, the name and the known publication date of each later edition. A successor is no end date. `valid_until` stays empty when the source gives none.

## Deadlines and record expansion

Interactive search applies a shared 30-second source-search deadline. SQLite progress handlers interrupt sidecar queries and fallback scans when the deadline expires or a browser cancels a bounded `search_kbs` request. The server records the canceled request and reports its source as incomplete; a separate request has its own cancellation event. The server orders the matches by key and reads the full records of the requested page only. It follows links for the results of the page, level by level. A request with `page_size` gets 200 links in each reply, and a request without it, or with 0, gets all links. `link_page.next_offset` is the value of `link_offset` for the next links of the same page. The link expansion stops when the request deadline expires or cancellation arrives and reports an incomplete link outcome. When the deadline stops the same link page before it can return a new link, `link_page.continuation` is `unavailable`. The reply keeps the matches and supplies `link_page.retry` for an explicit `time_limit: 0` request. The retry keeps the link offset when the server can pin the search order and restarts the search at offset 0 otherwise.

## Writer concurrency and SQLite journal modes

An idle read-only connection does not hold a read transaction between requests. A completed request also releases its SQLite read transaction. SQLite holds a shared read lock while a source `SELECT` runs in rollback-journal mode. A writer can begin and perform changes while that reader runs, but SQLite can return `SQLITE_BUSY` from the writer's `COMMIT` until the reader finishes. The bounded fallback scan can hold that lock for the duration of its active `SELECT`, up to the request deadline. The server cannot remove this SQLite rollback-journal limit without changing the source journal mode or reading a snapshot that can become stale.

SQLite WAL mode lets a writer commit while an existing reader finishes its snapshot. The server never enables WAL. An operator can explicitly enable WAL from an ontology write command with `uv run --offline --no-sync python kb/ontology.py --db PATH --wal load INPUT.json`; the mode change persists in that database. Run that writer command only when SQLite can change the journal mode. Other writer programs keep their existing journal-mode behavior. The MCP and HTTP servers remain read-only in both modes, and each later request sees committed changes.

The server connection's default SQLite busy timeout remains 5 seconds. A read can wait when a writer already holds an incompatible lock; a read-only server never obtains a write lock. In rollback-journal mode, a long active reader can delay a writer commit. WAL mode removes that reader-to-writer commit wait while preserving the reader's current snapshot.

## Verification

Run focused search regressions from the repository root:

```sh
PYTHONPATH=tests uv run --offline --no-sync python -B -m unittest -v \
  test_search_index test_search_pages test_exact_order test_multi_kb_search test_search_kbs_time_limit \
  test_mcp_catalog test_kb_search_benchmark
```

The offline benchmark `benchmarks/kb_search.py` compares substring scans with SQLite FTS5 on generated corpora. A future target-scale performance run should report index-build time, incremental refresh time, sidecar bytes, query p50/p95, indexed-result recall@k and fallback status at 1 million and 10 million rows. The benchmark does not measure source-specific relevance or linked-record hydration.

Run the existing comparison benchmark at 1 million rows with:

```sh
uv run --offline --no-sync python -B benchmarks/kb_search.py \
  --synthetic-rows 1000000 --mode both --rebuild-synthetic \
  --synthetic-db tmp/kb-search-benchmark/synthetic-1m.sqlite3 \
  --out tmp/kb-search-benchmark/result-1m.json
```

A fixture that holds another row count than the command names is still measured: the result has `row_count_match` false with both counts, and the exit code is 4. `precision_at_r` is 1 for a perfect result. A run at the time limit enters the percentiles with the limit as its value, and `_lower_bound` marks each value that such a run determines. A typo query reads 200,000 words of the vocabulary by default; `--vocabulary-limit 0` reads all words.

Run it again with `--synthetic-rows 10000000` and a distinct database/output path for 10 million rows. The benchmark measures its own scan and FTS5 fixture. It does not exercise sidecar build, the `search_kbs` page API, source filters or result hydration.
