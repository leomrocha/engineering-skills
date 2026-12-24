# SQLite indexed knowledge-base search backend

[Engineering Skills](../README.md) › [Architecture and implementation](../DOCUMENTATION.md#architecture-and-implementation)

Observation date: 2026-12-17. Actual implementation model: `gpt-6-luna`.

## Storage and index refresh

The MCP and HTTP catalog servers open canonical SQLite knowledge bases with SQLite URI mode `ro` and `PRAGMA query_only=ON`. The single-database MCP reader uses the same connection helper. The catalog server validates each source and commits that validation before it serves requests. Each request exhausts or closes its SQL cursors and removes its progress handler on success or error. The servers never create or update a knowledge base, change its journal mode, or build a search index.

The completed sidecar uses SQLite `journal_mode=DELETE`, which stores each committed cache generation in one database file. The builder migrates a version 6 cache from WAL by checkpointing and switching to DELETE mode before refreshing records. If an active cache reader prevents that switch or checkpoint, SQLite reports the cache unavailable and the builder stops without changing the source database. The reader accepts only the completed single-file DELETE-mode cache and never opens a mutable cache with `immutable=1`. It therefore opens the cache with SQLite `mode=ro` even when the cache directory denies writes. SQLite transactions keep each refresh coherent: readers see a committed cache generation, while a reader whose canonical source fingerprint changed gets `stale` until refresh commits. The writer does not copy the canonical database or publish a duplicate cache file.

The offline builder reads each source with SQLite `mode=ro` and writes a disposable SQLite FTS5 sidecar. The default sidecar path is `$XDG_CACHE_HOME/engineering-skills/kb-search/<24-hex-source-path-hash>.sqlite3`; when `XDG_CACHE_HOME` is absent, the builder uses `$HOME/.cache/engineering-skills/kb-search/`. Sidecar version 6 stores record IDs, revisions, language and subject filters, searchable text fields, term aliases, common public annotation facets, named and legacy numeric quantities, an FTS5 token index and an FTS5 trigram index. It does not store canonical records, evidence graphs or alias extension values.

Run the builder from the repository root:

```sh
uv run --offline --no-sync python -B kb/search_index.py build --db PATH_TO_KNOWLEDGE_BASE.sqlite3
```

Supply `--index PATH_TO_SIDECAR.sqlite3` to select a sidecar path. The builder compares the source file identity, size, modification time, WAL metadata and SQLite schema version. An unchanged source returns `status=current` without scanning record content. A changed source triggers an offline comparison of search documents; the builder updates changed documents, removes deleted documents, refreshes the autocomplete term table and marks the sidecar current only when the source fingerprint stays stable through the build. The builder never writes the source database.

The server checks the sidecar version and source fingerprint before an indexed search. A missing, stale or unavailable sidecar starts a bounded read-only fallback for ordinary lexical search. Structured `annotation_filters` require sidecar version 6 and return an incomplete source state with no fallback matches when the sidecar is missing, stale or unavailable. The source response keeps `index=bounded-readonly-fallback` for ordinary lexical queries and adds `index_cause=missing`, `index_cause=stale` or `index_cause=unavailable`, with a reason naming that cause. The fallback obeys the request deadline and result cap; kind filters skip unrelated record scans, and subject mappings load only when a requested kind needs them. A sidecar version change makes existing indexes stale until the explicit offline builder refreshes them. The server does not silently return an empty result after an index error.

## Values kept between calls

The server process keeps values that need a full read of a table. `kb/file_cache.py` stores such a value for one database file until the device, inode, size or times of the file or of its write-ahead log change. `kb/discovery.py` keeps the words of the stored written forms and the meaning IDs of each entity this way. A connection with an open write transaction and a database in memory get no stored value.

The first call for a file runs the full SQLite file check. When a file with a passed check changes and keeps its inode, `FileChecks` in `kb/mcp_catalog.py` runs the next full check on one thread beside the answers, and the call checks the schema only. A failed check refuses the next call with its reason. The call after that refusal runs the full check again.

## Search request fields

Calls to `search_kbs` without `page_size` keep the existing exhaustive behavior. Interactive callers add `page_size` to use indexed bounded search. `page_size` accepts 1–100 results; `offset` accepts 0–400. The response includes `page.offset`, `page.page_size`, `page.has_more` and `page.next_offset`. Callers pass `page.next_offset` as `offset` on the next request.

Callers can filter with `sources` (catalog aliases), `kind` (one record kind), `kinds` (an array), `language` (a BCP 47 language tag), `subject` (a subject ID or indexed subject label), and `annotation_filters`. Annotation filter keys are `quantity_name`, `unit`, `minimum`, `maximum`, `status`, `verification_status`, `figure_role`, `figure_type`, `axis`, `source_scope`, `evidence_role` and `unresolved`. Numeric bounds require an explicit case-sensitive unit. Bounds and quantity status apply to one stored quantity row. Top-level fact verification status is independent. A legacy `numbers` value enters the numeric index only with an explicit top-level unit and keeps an empty quantity name. Empty `term` enables a filter-only search. Structured filters apply to fact records; mixed discovery, media or private requests report unsupported paths as incomplete. The sidecar indexes `statement`, `passage`, `fact`, `resource` and `media` records. Fact aliases include lexical forms for subject and object entities. Media documents include metadata and segment text. Authorized `private` records use a deadline-limited literal substring candidate scan, reported as `index=bounded-private-scan`; the server hydrates stored references only for returned page entries. Private records do not use FTS5 modes, language or subject filters. The server intersects requested kinds with record kinds supported by each source.

The `mode` field accepts:

- `auto`: all query tokens must match; a query surrounded by quotes uses phrase matching. When no record holds all tokens, records with any subject word of the query match, and the source state has `words="any subject word"`. Words that name no subject, for example `how` or `comment`, do not count.
- `hybrid` and `semantic`: see `docs/kb-vector-search.md`. A query of three words or more without a mode uses `hybrid` when the operator turned vector search on.
- `exact`: match an exact record identifier or authored term alias.
- `phrase`: match the ordered phrase.
- `prefix`: match query-token prefixes.
- `substring`: match indexed three-character substrings; shorter terms return no trigram match.
- `wildcard`: apply `*` and `?` within terms after the trigram index narrows candidates; a literal run of at least three characters is required.
- `typo`: find vocabulary terms within one edit for query words up to five characters and within two edits for longer query words, then rank document candidates with BM25. The original three-character prefix returns at most 4,096 terms; each alternate initial-ASCII prefix returns at most 256 terms. Candidate caps can omit corrections in dense vocabularies, and loose matching can return false positives.

SQLite FTS5 computes BM25 over all indexed record kinds in each source. It weights identifiers 8, titles 5, body text 1, aliases 6 and subjects 4. Lower SQLite BM25 values rank first within a source. The server combines source-local ranks with reciprocal-rank fusion; it does not compare BM25 magnitudes from separate databases. Stable ties use source alias, record kind, identifier and revision. Each returned result includes `bm25`, `rank_score` and `match_explanation` with the query mode, matched fields, ranking method and source-local rank.

The `search_autocomplete` tool accepts `term`, optional `sources` and `limit` (1–20). It returns vocabulary-prefix suggestions and per-source index status. If the sidecar is unavailable, the tool uses the source's term-alias table for bounded fallback suggestions.

## Deadlines and record expansion

Interactive search applies a shared 30-second source-search deadline. SQLite progress handlers interrupt sidecar queries and fallback scans when the deadline expires or a browser cancels a bounded `search_kbs` request. The server records the canceled request and reports its source as incomplete; a separate request has its own cancellation event. The server selects a bounded candidate page before hydrating full records. It follows links only for page results, with at most 200 expanded records and 500 link edges. The link expansion stops when the request deadline expires or cancellation arrives and reports an incomplete link outcome.

## Writer concurrency and SQLite journal modes

An idle read-only connection does not hold a read transaction between requests. A completed request also releases its SQLite read transaction. SQLite holds a shared read lock while a source `SELECT` runs in rollback-journal mode. A writer can begin and perform changes while that reader runs, but SQLite can return `SQLITE_BUSY` from the writer's `COMMIT` until the reader finishes. The bounded fallback scan can hold that lock for the duration of its active `SELECT`, up to the request deadline. The server cannot remove this SQLite rollback-journal limit without changing the source journal mode or reading a snapshot that can become stale.

SQLite WAL mode lets a writer commit while an existing reader finishes its snapshot. The server never enables WAL. An operator can explicitly enable WAL from an ontology write command with `uv run --offline --no-sync python kb/ontology.py --db PATH --wal load INPUT.json`; the mode change persists in that database. Run that writer command only when SQLite can change the journal mode. Other writer programs keep their existing journal-mode behavior. The MCP and HTTP servers remain read-only in both modes, and each later request sees committed changes.

The server connection's default SQLite busy timeout remains 5 seconds. A read can wait when a writer already holds an incompatible lock; a read-only server never obtains a write lock. In rollback-journal mode, a long active reader can delay a writer commit. WAL mode removes that reader-to-writer commit wait while preserving the reader's current snapshot.

## Verification

Run focused search regressions from the repository root:

```sh
PYTHONPATH=tests uv run --offline --no-sync python -B -m unittest -v \
  test_search_index test_multi_kb_search test_search_kbs_time_limit \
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

Run it again with `--synthetic-rows 10000000` and a distinct database/output path for 10 million rows. The benchmark measures its own scan and FTS5 fixture. It does not exercise sidecar build, the `search_kbs` page API, source filters or result hydration.
