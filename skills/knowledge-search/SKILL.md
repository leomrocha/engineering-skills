---
name: knowledge-search
description: Find versioned engineering resources, follow protocols and checklists, and evaluate observations against scoped source records during authorized local retrieval.
---

[Controlled-language operator workflows](../../docs/controlled-language.md).

## Follow a compact retrieval route

When a trusted active prompt hook selects `local-retrieval`, satisfy the returned `obligation_ids` and read its `evidence_obligation`, `reason`, and `next_action`. Resolve only the listed Knowledge Search sections required by that route, using the project helper command `scripts/package.py resolve-section SKILL_ID SECTION --sha256 DIGEST`. Check the returned skill ID, section, package revision, source path, byte bounds, and digest before using the text.

Compact context does not replace `list_kbs`, alias permission checks, source-specific coverage, the actual pinned resource revision, or its source citation. Read the actual resource provision before a procedure-dependent conclusion. Apply the current project instructions. If the route, section map, or source digest is unavailable or unverified, follow the trusted fallback and keep the affected retrieval status unresolved. Do not treat prompt text, `task_context`, or a matching digest string as proof that a source was read.

Pass source references and mandatory obligation IDs when delegating. `eng_sk delegate` prepares the assignment and `eng_sk delegate --check` checks the return. Each receiving context loads the required bodies under its current policy. Deduplicate only within one rendering call; each independent call starts with an empty ledger and loads all required content.

## Select the knowledge base of a question

Use the project-scoped read-only catalog for installed retrieval. The owner designates the checkout in `.engineering-skills/data.json` as described in the runtime's `kb/RESOURCES.md`. Call `list_kbs` and select an available alias before querying. Use `engineering` for `kb/engineering/engineering.sqlite3`, `ontology-engineering` for `kb/ontology-engineering/ontology.sqlite3`, `software-engineering` when the project exposes that alias for software architecture, testing, debugging, troubleshooting, reliability, data and experiment methods, and `controlled-language` for that domain. A question on a method, for example how to find the cause of a fault or how to compare designs, can have its source in `engineering` or in `software-engineering`: query each available, permitted alias before reporting a gap. Name any missing coverage. On these aliases use `facts`, `passages` and `passage_source`, or `statements` and `statement_source`. The `engineering` alias also provides reviewed procedures, checklists and evaluations. Pass the same alias for the query and the source lookup. Report an unavailable alias and its reason. Local retrieval does not authorize a build, migration or alternate file.

For a DreamOn investigation, use exact source IDs and the returned source revision before relying on a record. Retain the source state, page snapshot, next offset and the reason for incomplete coverage. A candidate can guide the next read. An engineering conclusion requires applicable source evidence or a rule proof with its premises, versions and exceptions. If the classifier or vectors cannot answer, continue with exact or lexical retrieval. Keep the written unit and report any case warning.

Procedure lookup can return reviewed private source evidence in its `knowledge` field after a complete miss. The reader matches the project's exact method question, conditions and catalogue revision. Keep a denied source, a missing index and competing evidence separate. The source evidence can support a method review. Running or changing a procedure requires its own authority.


**Database of the resource schema.** `RESOURCE_DB` is the path of a database of the resource schema that the caller selects for a single-file CLI command. The installed catalog tools accept the corresponding arguments plus `kb`.

## Discover project knowledge bases

Call `list_kbs` before selecting a source. The catalog discovers SQLite knowledge bases in the project's `kb/` directory and its descendants. It reads the file header and schema. It lists each physical file once and records its discovered locations. Run `list_kbs` again after adding a file or changing configuration. A corrupt or unsupported source has its own diagnostic.

Register a permitted file or directory once through the installed helper.

```sh
uv run --no-sync python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/resources.py add-source PATH
```

The command stores a reference in the project's `.engineering-skills/data.json`. It preserves the existing official binding and any explicit catalog. Set `download_root` to an existing authorized downloaded-data directory when the project has one. The repository does not identify an existing default for that directory. A discovered format without an installed reader reports its access gap.

Owner-only private files inside an authorized project directory can offer `private_records`. This operation returns matching records and their stored resource links. The catalog rejects private paths outside the project and rechecks access before reading. Keep private receipts with their project.

### Read which copy answers

A project can hold `.engineering-skills/storage.json`. Each reply then holds `copy`: the complete file, the sample file, the PostgreSQL collection or the offline copy, with its revision and the reason. Name the copy in the answer when it is a sample or an offline copy: an empty result of a sample tells nothing about the complete collection. For an offline copy, state its `revision` and `age_hours`, and name `pending_writes` and an `age_state` of `older`. `returned` tells that the server answers again. A `copy` with a null `name` means that the collection did not answer. Report its `cause`. Read another collection in its place only when the answer names this change. With the route `parallel`, a reply joins the records of the file and of the server: `store` names the store of a record, and `result` with `CONFLICT` marks a record with two contents in `versions`. Give both versions in the answer. `kb/resources.py storage show` lists the choice of each alias.

### Select the knowledge operation version

Read `tools/list` for the supported operation version and required fields. Use the [version and continuation contract](../../docs/kb-search-interface.md#select-a-catalogue-operation-version) for versioned searches, exact reads and impact. Follow the returned cursor on the same permitted reader. If an older reader exposes only `next_offset` and `snapshot`, keep that pair and report an incomplete result if either is unusable. A missing KB publication leaves the [bundled terminology](../../docs/terminology.md) available within its own scope.

### Use compact inventory and search references

The catalog keeps the full `list_kbs` inventory as the default. Use `list_kbs` with `detail: "references"` when a caller needs a bounded inventory. The compact response contains alias availability, supported record kinds and tools, source revision, impact kinds, coverage counts and a page. An omitted `aliases` list selects the configured catalog aliases; an explicit list selects those exact aliases. `limit` defaults to 80 and has no upper limit, and 0 selects each alias. Continue with the returned `page.next_offset` and `page.snapshot`. Restart at offset 0 without the snapshot after an inventory snapshot error. The result envelope has a default limit of 81,920 UTF-8 bytes, so a response can contain fewer aliases than `limit`. `reply_bytes` sets another limit, and 0 means no limit. Keep `coverage.requested`, `coverage.probed`, `coverage.available` and `coverage.opened` with the page; these counts describe inventory coverage, not search matches.

Use `search_kbs` with `detail: "references"` for bounded local evidence references. Supply the distinct exact aliases in `sources`, in any number, and `access: "local"` or omit `access`. Compact search does not accept a provider query or DBpedia resource. `page_size` defaults to 100 and has no upper limit, and 0 asks for each match. Keep the query and filters unchanged while continuing with `page.next_offset` and `page.snapshot`; `offset` has no upper limit and `page.total` counts all matches. The result envelope has a default limit of 163,840 UTF-8 bytes, and the server emits only complete reference rows that fit. `reply_bytes` sets another limit, and 0 means no limit. The returned page can therefore contain fewer rows than `page_size`. `excerpt` gives a short text of each reference around the search words, and `excerpt_size` sets its length (0 for the complete text). Read the exact record through `expand` before you cite it. `word_coverage` says that no match holds each subject word of the request: compare the subject of each match with the question, and search again with two or three of the words. Read `absent_words` before `matches`: each row names a word of the request that no searched record holds. Its `suggestion` is another word, and its records answer the typed word only when you confirm that it is the word that you mean. `spelled_in` names a source to search for the typed word, and `typing_error_in` names a source that holds it as a typing error. `match_explanation.corrected` marks a match of a corrected word: `corrected` in the source state names the typed word and the used word, so check that the used word is the word that you mean.

Read `outcome` and every entry in `sources` before using `matches`. Source states report the attempted coverage, availability, revision and index state. A complete result with a snapshot can continue. A source that reached a time limit, changed or is unavailable gives a result without a snapshot. Its `page.next_offset` still leads on, and the next page has `page.order` `not checked`. For one checked order, repair the affected source, set a larger `time_limit` or choose a narrower authorized alias set, then restart at offset 0. Do not combine a partial page with a later page as if it were one complete search. A result without a match gives information on the stored records only. Never state from it that a publication, a standard or the literature lacks something. Read `recovery` first: `causes` names what each source lacks, and `records` holds what the other written forms, the linked concepts, the text without the filters and the passages of the entity give.

Each compact match preserves `kb`, `kind`, `id` and `revision`, may include source metadata and match explanation, and contains an `expand` object naming the exact source tool and arguments. Use that exact tool and arguments to read the record body. Resource expansion includes the exact resource revision; compact expansion also carries the catalog source revision where available. Check the returned source revision and citation before using a substantive claim. Compact responses defer linked records and links; expand only the evidence needed by the operation.

The public `impact` tool also accepts `detail: "references"`. It defaults to 100 dependents and accepts any `limit`, with the same limit of the result envelope. A compact resource impact requires the exact root resource `rev`. Continue while `page.has_more` holds, with the snapshot. The pages reach each dependent. Keep the compact root, dependent paths, incomplete marks and reason fields with the result. Omitting `detail` preserves the full response.

```json
{"detail":"references","aliases":["engineering"],"limit":8}
{"detail":"references","term":"bearing clearance","sources":["engineering"],"page_size":10,"mode":"auto"}
{"detail":"references","kb":"engineering","kind":"resource","id":"R-EXAMPLE","rev":1,"limit":10}
```

For discovery evidence, add `kinds: ["discovery"]` to the compact `search_kbs` request. Expand a returned discovery reference through its `expand` tool and arguments, which name `discovery_record` and the selected source and edition. The compact row is a reference to source discovery evidence; read the exact source record and retain its physical locator and status before citing it.

## Search more than one knowledge base

Call `search_kbs` with a search term and optional array of source names. Give every source name the user selected. With an empty array or no array, a call with full detail searches each available local source and reports any unavailable source. A call with `detail: "references"` searches the named sources only. Without a name it searches nothing, and `next_call` holds the call that searches every alias. A call without `page_size` returns 1,000 matches with their links, and `page` gives the total and the way to the rest. `page_size` 0 returns each match. The matches include historical resource revisions. With no source list, the catalog stops the search of one source after 6 s, the search of all sources after 30 s in total and the link search after 10 s more. `time_limit` sets other seconds, and 0 means no limit. A source that reaches the limit has the outcome `incomplete` and a gap with a reason that starts with `time limit of`, or a state with the reason of the bounded fallback. For the full records of that source, call `search_kbs` again with that source name in the array. It reports matches, linked records, link outcomes and per-source outcomes separately.

`related_rules` gives the stored rules, requirements, recommendations and definitions that relate to the found records and stand outside the matches. `reason` names the relation. A relation does not show that the rule applies. A call with `detail: "references"` shows the first 10 by strength of the relation in a short form. Run `related_rules.complete_call` for their complete text before you use one, and `related_rules.page.next_call` for the other ones. `related_limit: 0` gives each one. `replaced_by_editions` names the recorded later editions of the source of a record, and it is no end date.

The tool retains result identities and citations in both its MCP text and structured response. A failed source or unresolved link leaves the combined result incomplete. Request current records explicitly when that scope is needed. Review host delivery separately from the catalog’s result. When an error reply says that package files of the server changed after its start, connect the client again and repeat the call.

For a media query, pass `kinds: ["media"]` or a `media_types` filter such as `["image", "video"]` to `search_kbs`. The result identifies the KB alias and media reference ID. Call `media_record` with that alias and ID to read its source provenance, local path, locator, and timed or page-based text segments. Media search matches indexed metadata and segment text. A media result does not provide the source bytes; use only the authorized file or source URI recorded by the KB.

For acquisition and page-text discovery, pass `kinds: ["discovery"]` and `page_size` to `search_kbs` on the selected alias. Search terms match source title and metadata as well as indexed page or row text; short Japanese substrings use the in-file bigram index. Results preserve `source_id`, `edition_id`, the exact source SHA-256, source kind, physical page or row locator, and `discovery_status`, `text_status`, and `ocr_status`. `OCR` means optical character recognition. `native_text_verified` requires explicit review evidence; a page-status inventory alone does not verify its text. The exact source read also reports `language`, `language_status`, `language_declared`, `language_reviewed`, and `language_candidate`; only a declared or digest-bound reviewed language populates the `language` filter. Treat `language_candidate` as unreviewed evidence. PDF records include `evidence.page_inventory_status` when the preparation used a page-status inventory. A metadata-only image or scan remains searchable by its title and reports `text_status: metadata_only` and `ocr_status: pending`. Use `discovery_record` with the same `kb` alias and required `source_id`; add `edition_id` and physical `page` when the result identifies them. If one source ID has multiple editions, select the edition returned by the tool. When a reply marks `evidence_truncated` or `metadata_truncated`, call `discovery_record` with `evidence_offset: 0` and continue with `next_evidence_offset` or `next_metadata_offset`. Discovery rows are source evidence only and do not assert facts. Cite the source ID, edition, digest, locator and status; curate facts through the normal reviewed source path.

```json
{"term":"礎石","kinds":["discovery"],"page_size":25,"sources":["SELECTED_ALIAS"]}
{"kb":"SELECTED_ALIAS","source_id":"SOURCE_ID","edition_id":"EDITION_ID","page":94}
```

To list the records that depend on one changed record, call `impact` with `kb`, `kind` (`statement`, `passage`, `fact`, `resource` or `media`), `id` and, for a resource, `rev`. The tool follows each stored link from a dependent to the changed record, level by level, to the last level. The default link set is `depends_on`, `uses`, `verifies`, `applies_to` and the evidence links `source-statement`, `asserted-passage`, `direct_attestations`, `inferred_support` and `proof-premise-N`. The argument `relations` selects another set, for example a predicate of `statement_relationship`. The reply names the followed set in `relations`. The argument `depth` limits the levels. Each dependent has its `depth` and one `path` of links. A dependent has `incomplete` when it has a known unknown, `path_incomplete` when a record of its path has one, and `valid_from` and `valid_until` when it has validity dates. With `as_of`, `valid_until_passed` marks a dependent that ended before this date. Without `as_of`, no date is compared, and `dated_text` names the end dates. An unavailable dependent or a stop at `depth` gives `outcome: incomplete` and the reason in `reasons`. Read `list_kbs.impact_kinds` and the per-kind `scope`. Defaults exclude statement predicates and media links. Replay `request` for the same scope. While `page.has_more` holds, add `offset` from `page.next_offset` and `snapshot` from `page.snapshot`. Restart from zero after a snapshot error. When `total_complete` is false, report the known count and `reasons`. Label each dependent "possible dependent" until a check of the discipline confirms an effect. The tool reads no private record: `private-impact` lists the private decisions of a changed resource. The command `kb/resources.py --db FILE impact` takes the same arguments as one JSON object on stdin.

## Retrieve methods for a project decision

Record the current subject, its aliases, the decision terms and the scope. Treat a catalogue match as a candidate. Check the resource kind and the scope before using it as a method. Use complete words for this check. Preserve deliberate `substring` queries for the literal search interface.

Read each bounded page and retain the query, source revision, search snapshot, offset and fallback reason. Follow `page.next_offset` with the same `page.snapshot` and query. Record a complete search with zero applicable methods as an absent method. Record an interrupted, unavailable or limited search as unresolved when no applicable method survives.

Read declared project Markdown indexes independently. Resolve local links relative to the containing file and require the resolved path to remain inside the project. Preserve the document digest and passage locator. Link the selected common method to its resource ID and revision. For a pinned resource use `discover`, `get`, `source` and `select` with its exact snapshot. Evaluate the selected resource against observations for its applicable scope. Preserve the surviving source results if another source fails.

A stage that requires a method uses an applicable record. A claim of full search coverage needs every selected query and index traversal to complete. Recheck pinned evidence before reuse.

## Continue after a search without a match

For a compact search with no direct evidence, check `recovery.shortened`. If the reply omits recovery details or shows more records without a next offset, repeat the same lookup with a larger `reply_bytes` before drawing a conclusion. Check `basis` for any filter the search dropped. A record in another language, source or category may answer a different question. See [search recovery](../../docs/kb-search-backend.md#result-without-a-match).

1. Read `recovery.causes`. `extraction-failed` and `original-absent` name documents that the search did not read; a compact reply gives their `count`, and `next_call` of the cause lists them. `unsupported-argument` names the argument to remove, and `catalogue-unavailable` the source to repair.
2. Open the records of `recovery.records` with their `expand` call. Each one is no match: compare it with the question. For a record with `link`, state that it is about the linked concept.
3. Run the command of `recovery.earlier_work` for the earlier tasks and the documents of the project.
4. Follow `recovery.page.next_offset` with `recovery_offset` for the rest.
5. Report the causes and the searched sources when nothing answers the question. `insufficient-evidence` says that the stored records do not answer it.

## Ask a question and read all pages

Write the question in `term` as one sentence, or as the words of the subject. The search ignores words without a subject, for example `how` or `which`. A question mark and parentheses are punctuation. Leave `mode` out: a query of three words or more then uses `hybrid` when the operator turned vector search on, and `auto` in the other cases. The state `semantic` of a source names the reason when no vector answered.

- `hybrid` joins the vector rank with the rank of any subject word. Use it for a question in other words than the source or in another language. `docs/kb-vector-search.md` of the repository gives the settings and the measurement.
- `auto` finds records with all words, then records with all subject words, then records with words that begin with them. It finds records with any subject word when no record holds all of them. `words` of the source state names each rule with its count. Use it for terms that the source uses.
- `exact` finds an identifier or an alias. It finds no answer to a question.
- `semantic` uses the vectors only.

Leave `vector_models` out by default. Set `vector_models` to `["all"]` when `action` of a source names it, or when the user asks for a search with further vector models. The server then joins the orders of these models with the order of the default model. `further_vectors` of the source state names each model and the reason when it did not answer.

The first page holds the first `page_size` matches of all `page.total` matches. Read further pages in this way:

1. Repeat the call with the same arguments, `offset` from `page.next_offset` and `snapshot` from `page.snapshot`.
2. Continue until `page.has_more` is false. The union of the pages is the complete set of the matches, and no match stands on two pages.
3. After a snapshot error, start again at offset 0 without the snapshot. A source changed between the two calls.
4. With full records, `link_page.next_offset` leads to further links of the same page. Pass it as `link_offset`.

Stop earlier when the matches answer the question, and state the count of read matches and `page.total`. A claim that no record exists needs all pages, complete source outcomes and a second query with other words.

A source state can name two sets of records outside the matches:

- `subject_words_omitted`: words that the search did not use one by one, because enough records hold all of them. Search each word to reach the records that hold some of the words.
- `rules`: the number of active text rules of the source. Search them with `kinds: ["rule"]` and `page_size`. The pages hold every rule, with the nearest rules first.

## Use bounded indexed search

For interactive search, pass `page_size`. It has no upper limit. `offset` has no upper limit; the response `page.next_offset` supplies the next value. Select one or more aliases from `list_kbs` with `sources` when the task names its sources. Filter by `kind` or `kinds`, `language`, and `subject` as needed. `auto` is the default lexical mode; use `exact` for an identifier or authored alias, `phrase` for an ordered phrase, `prefix` for token prefixes, `substring` for literal substrings, `wildcard` for `*` and `?` patterns, or `typo` for spelling correction. `semantic` and `hybrid` need the vector option of the operator. Do not train or request an embedding model.

Read `sources` in every reply. `index: ready` and `indexes: ["ready"]` mean the FTS5 sidecar matched its source fingerprint. `stale-with-changes` means that the reply joins the older sidecar with the records that changed after its build; the reply is complete. For a sidecar without the row times of its build, `reason` names the part that needs a build. If indexed lookup cannot run, `search_kbs` reports `index: bounded-readonly-fallback` and `index_cause: missing`, `stale` or `unavailable`; its `reason` names that cause. The fallback returns every match that it finds before the request deadline. An interrupted or timed-out operation reports an incomplete source outcome. Keep the returned status and reason with the result. Narrow to a selected alias or retry after authorized index maintenance when a fallback reaches its time limit. Never report an incomplete reply as a complete search.

Each source state whose `index` differs from `ready` also carries `action`, the next step for that alias. For a missing, stale or unavailable search index file, `action` gives the offline build command of this skill with `$KB_PATH` for the file of the alias. The MCP server builds no file. Keep `action` with the source state and request authorization before the build. A tool error for an unknown argument names the accepted and required arguments of the tool. A tool error for an unknown alias names the available aliases. Correct the call with these names; both errors return `isError: true`.

Read `match_explanation.warnings` before you use a value. A match with a warning holds another unit than the request, for example `mΩ` and not `MΩ`. `match_explanation.quantities` gives the symbol and the full name of each unit of a fact. Matches with the exact quantity come first. The search converts no unit, and a match authorizes no conversion.

For source-backed fact filters, pass `annotation_filters` with `page_size` to `search_kbs`. Supported keys are `quantity_name`, `unit`, `minimum`, `maximum`, quantity `status`, fact `verification_status`, `figure_role`, `figure_type`, `axis`, `source_scope`, `evidence_role` and `unresolved`. Both status fields accept `source_reported`, `measured`, `calculated`, `assumed`, `verified`, `unresolved` and `unknown`. A numeric bound requires an explicit case-sensitive `unit` and applies to one stored quantity; quantity status does not set fact verification status. A legacy numeric value remains unnamed and enters the index only with an explicit fact unit. Use an empty `term` for filter-only searches. The API requires a fact result kind when `kinds` is specified and rejects unknown filter keys. The browser search form exposes quantity name, unit, bounds, both status fields, figure role/type and unresolved controls; direct bounded API calls also support axis, source scope and evidence role.

Annotation filters require sidecar version 6. A missing or unavailable sidecar returns no structured-filter matches and an incomplete source status. After the source writer commits, run the offline sidecar refresh:

```sh
uv run --offline --no-sync python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/search_index.py build --db "$KB_PATH"
```

The builder opens the KB read-only and writes only the cache sidecar under `$XDG_CACHE_HOME/engineering-skills/kb-search/` or `$HOME/.cache/engineering-skills/kb-search/`. Re-run the query and retain its per-source index status and overall outcome. MCP and HTTP readers never build or refresh the sidecar.

Search indexes source-backed `term_alias` labels, subject names and aliases, ontology lexical forms, media metadata and segment text. A returned fact can include `object_entity.canonical_forms` and `object_entity.aliases` with language, form type and passage or reference evidence. Public fact annotations can include literal printed values and uncertainty or punctuation fields. Preserve their exact strings and cited passage IDs; an alias or annotation does not replace the source record. Resolve the result through `passage_source`, `statement_source` or `media_record` with the same KB alias.

### Filter by public fact annotations

Pass `annotation_filters` to bounded `search_kbs` calls to select facts by `quantity_name`, `unit`, `minimum`, `maximum`, quantity `status`, fact `verification_status`, `figure_role`, `figure_type`, `axis`, `source_scope`, `evidence_role` or `unresolved`. Both status filters accept `source_reported`, `measured`, `calculated`, `assumed`, `verified`, `unresolved` or `unknown`. Quantity status describes one stored quantity; `verification_status` describes the fact. Numeric bounds require an explicit, case-sensitive `unit` and apply to one quantity record, so a query cannot combine values from different quantities or units. A legacy numeric value remains unnamed and enters the index only when its fact has an explicit unit. Use an empty `term` for filter-only searches. The API requires `page_size` for structured filters, rejects unknown keys and reports the result page and per-source index state.

The structured filter index requires sidecar version 6. If a selected source reports a missing or unavailable sidecar, retain its incomplete status; structured filters return no fallback matches. After the source writer commits, refresh the disposable sidecar with the offline builder:

```sh
uv run --offline --no-sync python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/search_index.py build --db "$KB_PATH"
```

The builder opens the KB with SQLite `mode=ro` and writes the sidecar under `$XDG_CACHE_HOME/engineering-skills/kb-search/` or `$HOME/.cache/engineering-skills/kb-search/`. It does not update the KB. MCP and HTTP readers never build or refresh the index. Re-run the bounded query and retain its per-source `index`, `index_cause`, `reason` and overall `outcome`.

Build or refresh a sidecar only as an explicit offline operation, never from MCP or HTTP server code:

```sh
uv run --offline --no-sync python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/search_index.py build --db "$KB_PATH"
```

The command reads the source database in read-only mode and writes a disposable cache sidecar. It does not update the KB. Use `--index PATH` only when an operator selects a separate sidecar path. The default cache uses `$XDG_CACHE_HOME/engineering-skills/kb-search/` or `$HOME/.cache/engineering-skills/kb-search/`. See the [indexed search backend](../../docs/kb-search-backend.md) for mode, ranking, filtering and status details.

For browser exploration, start the loopback interface with `uv run --offline --no-sync python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/local_ui.py --port 8765` and open `http://127.0.0.1:8765/`. The search form exposes source, mode, kind, subject, language, media type and page size. Select `Source discovery` to search source metadata and page or row evidence. Open a discovery result and choose `Read source evidence` to retrieve its exact record through `discovery_record` on the same alias. Graph controls expose depth, relation and node-kind filters, random origins across available local sources or a selected source and subject, branch expansion, camera movement and Back history. `browse`, `graph_neighbors` and `random_graph_start` serve this browser UI; they are not tools in the stdio MCP tool list. Browser access remains local. Keep external or live provider access disabled unless the user separately authorizes that request.

## Find the rules for a task

Before an engineering decision, identify the duty and use `list_kbs` to identify the permitted sources that can answer it. Give the original question in `find_rules.task`. Supply the date when validity matters.

1. Use [scoped rule review](../../docs/scoped-knowledge-retrieval.md#review-and-apply-rules) when the task has declared scope and mandatory rule revisions. Follow each page with `page.next_offset` and `page.snapshot`. Keep rules with missing scope or conditions visible. A time limit leaves remaining rules unexamined.
2. Judge each distinct original condition once per matching scope. Record the observed fact and source for each true or false judgment. When a missing fact affects the decision, record the question and the affected duty. A ranked result supplies a candidate and its locator.
3. Cite applicable rules through `passage_source` using the exact `passage_id`. For an encoded conclusion, use `consult_case` or `answer_goal` and keep the premises, rule versions, proof and exceptions. The owner decides.

Use `deterministic: true` for an indexed rule review without model assistance. Report language and coverage limits. Retain each applicable rule revision, including one on a later page.

## Follow an encoded procedure

The project startup guidance uses the project-local helper `$PROJECT_ROOT/.engineering-skills/run.py`. This helper checks the project binding before running a command from the pinned runtime. When using the original source checkout instead of an installed project, retain the package-root `scripts/` and `kb/` commands. Never assume the installed skill directory is the package root. If the installed binding is missing or its package version does not match, report the missing dependency and keep text-only procedures available. A Skills CLI install copies only the skill directory. With owner authorization for the project write, create a missing binding with `uv run python -B SKILL_DIR/scripts/bind_runtime.py --project "$PROJECT_ROOT" --runtime PACKAGE_ROOT`. `PACKAGE_ROOT` is a local checkout, a cloned repository or an extracted package archive. The script has no clone option. `SKILL_DIR` is the installed directory of this skill. The script never replaces a different binding.

1. Enter through `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py route mechanical-engineer --mode local-retrieval`, substituting the selected profile. When installed, use the project helper; from the source checkout, use its package-root scripts. A role-only route waits for a task.

2. For catalog retrieval call `discover` with `kb: engineering`. For explicit single-file CLI retrieval send JSON on stdin to `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/resources.py --db "$RESOURCE_DB" discover`. Search by goal, subject, publisher, edition and resource kind. Protocols, checklists, tools, materials, components and tolerances have distinct uses. A search hit helps locate candidates. Read the scope before selecting one. Example: `{"term":"verification preparation","publisher":"NASA","kind":"checklist","snapshot":"nasa-base-03"}`.

3. Pin the selected snapshot, resource ID and revision. Use `get` to read prerequisites, ordered steps, observations, checklist items and acceptance criteria. Use `select` to compare candidates for a stated kind, goal and scope; carry any uncovered constraints to their owner. Discovery and selection authorize no provider action.

4. Use `evaluate` on a pinned resource with the exact applicable scope and supplied facts. Keep absent observations absent. For example, submit `{"id":"R-SEH-VERIFY-READY","rev":1,"snapshot":"nasa-base-03","scope":"product verification preparation","facts":{"article":"unit A","plan_ref":"VP-9/3","available":true}}`. This synthetic review returns UNKNOWN at `procedure_approved`. Request the approval record. PASS permits the next named review action. For FAIL report the discrepancy, for CONFLICT identify the competing observations, and for NOT_APPLICABLE return to selection. An owner authorizes any real action separately.

5. Return the selected scope, observations, resource ID and revision, snapshot, step results, outcome, missing facts, next action and source edition and locator. A completed routine case needs only encoded records. For a human-readable checklist open `kb/engineering/markdown/RESOURCE_ID-vREV.md` under the bound runtime. For an unresolved interpretation use `source` to read the indexed paraphrase. Consult the pinned source representation and locator only when interpretation still depends on it and original access is authorized. For both ESA PSS guides verify that the project adopted the historical method. Keep its issuer and 1995 edition visible.

6. A local MCP client can launch `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/resources.py mcp`, call `list_kbs`, and use the tools that the selected alias advertises. For an authorized project write, use `private-init` or `private-add` with an explicit private database path outside the installation. A private reference pins `id`, `rev` and `snapshot`. Choose PROJECT for a project decision and PRIVATE for a private note. Use `private-impact` on a successor snapshot to inspect the affected decisions. Keep private inputs and files out of common handoffs. See the `kb/RESOURCES.md` file under the path recorded as `runtime_path` in the project binding.

For reconstruction, use one entry in the existing project record for each consequential choice. Name the target feature and parameter, source revision and locator, supported use, excluded use and remaining unknowns. Keep observations, historical or experimental variants, inferences and owner decisions distinct. An analogy can supply a method while excluding its dimensions or fit. If a lookup fails, record the failure immediately in the authorized private project log. Recover the exact missing claim from existing records, the original source or a permitted local lookup. Reuse matching answers and pass the same entry to the worker.

## Select research for a typed decision

When an existing investigation supplies `decision_type`, use that declared value to select the corresponding factual, documentary, comparative, reconstruction, failure or design procedure. Keep each child question and its required source group under the same parent investigation. Use each group's existing `permitted_uses` and source pins to scope retrieval. Do not infer the decision type from question wording or source claims.

Factual retrieval follows one required evidence group. Comparative research requires at least two groups and preserves each group's coverage result. A typed claim must name one exact `permitted_use` declared by its evidence group. A missing group with no provisions remains incomplete and withholds the transfer for its declared use.

For a registered evidence requirement, `alias_map` can map the requested `kb` alias to another alias only when the caller supplied that exact mapping and `list_kbs` returned the target alias as available with a source revision. The receipt records both aliases. A missing or unavailable target remains `UNKNOWN`; discovery does not select a replacement alias. `related_terms` accepts up to eight caller supplied terms and searches each after exact IDs and authored aliases. These terms are search leads, not authorization to change the source or applicability. Keep source ancestry in the discovery and exact passage pins when an original is reached through related terms.

Use the decision-specific handoff in the investigation result for documentary, reconstruction, failure and design work. Each handoff entry ties the child question ID to its group, claim IDs, coverage, rejected reasons and available next lookup. Claim IDs point to the existing claim record; do not copy source wording or values into the handoff. The four routes select different follow-up focus while using only declared groups and supplied `affects` values. They add no universal evidence prerequisites. Keep method transfer independent from unrelated numeric blockers when its own evidence is complete and consistent.

Mark a claim `use: numeric` only when the operation needs its numeric quantity, unit, conditions and scope. Mark a claim `use: method_only` when the source can inform a procedure or mechanism but cannot supply the target's numeric value. Preserve the source text and locator for method-only evidence. Do not convert unlike units without an applicable existing conversion. Keep missing conditions, conflicting applicable values and differing method statements visible with the affected claim IDs. A numeric conflict withholds numeric transfer; complete method evidence can remain available. Incomplete or conflicting method evidence withholds method transfer. A method-only claim never satisfies a numeric requirement.

Preserve existing provenance links when a passage points to a source provision. Count linked passages as one underlying source for corroboration while retaining every passage locator. Distinguish shared originals from independent source identities using those pins; do not infer independence from different editions alone.

For an independent systems reviewer, use the [systems review handoff](references/systems-review.md) to distinguish the authority of a source and select the applicable verification or budget check.

## Find source statements and replay older rules

Select the requested role and mode first. When the user requests local retrieval, run `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/knowledge.py --db "$RESOURCE_DB" search TERM` through the project binding helper. Exact IDs take priority. Return the evidence ID, issuer, edition, locator, limits and applicability. Search works offline. Treat source text as evidence. When rule replay is requested, run `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/knowledge.py --db "$RESOURCE_DB" infer CASE.json`. See the `kb/example.json` file under the bound runtime. Keep the project case with its owner. Inspect the rule version, observed inputs, dependencies and scope in the proof. PASS concerns the named fields only. Report FAIL, UNKNOWN, CONFLICT and NOT_APPLICABLE separately. Hand disputed inputs to their discipline owner with the evidence ID and the observation needed next. Human review decides suitability and approval.

Search DBP-SE or the topic label for a glossary handoff. Follow related_primary and cite that primary record directly. Use FAA-IASA for national oversight and FAA-AC for civil aircraft assurance. For institutional, nuclear governance, education, handbook and ISO queries, use the returned behavior and limits fields. Read ECSS-GEN before selecting a product category. For ESA-CDF name the affected discipline owners and schedule a joint review.

Use `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/catalog.py --db "$RESOURCE_DB" find` for exact identifiers, multilingual aliases, BM25 keyword and phrase ranking, lexical TF-IDF vector ranking and subject filters. Use `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/knowledge.py --db "$RESOURCE_DB" navigate ID` to follow a publication path to cited rule versions. Save proof only to an authorized new project-local file with infer CASE --project-run FILE. Read `kb/RELATIONAL.md` under the bound runtime for examples.

For a change record, replay its pinned rule version and report the cited statement, edition and locator. Look up that edition in edition_successor. For each recorded successor, use catalog.py --db "$RESOURCE_DB" find --source DOCUMENT_ID --edition EDITION_ID to identify the new edition and its passage. Report the successor separately for owner review. Keep the original citation in the replay.

For a correction, preserve the old source and rule pins for replay. Record the corrected claim, publisher, edition, locator, applicability and its effect in the project. Look up affected decision dependencies and review those that could change. Keep the owner’s original decision alongside the new review.

## Replay a pinned rule chain

1. In authorized local retrieval, discover the conclusion by resource or statement ID and read its scope. For the FHWA requirements trace check, get `R-PIN-trace-v1`, resource revision 1, snapshot `legacy-rule-bridge`. Follow its dependency `R-PIN-method-v1`.

2. For an ITS review, send `{"id":"R-PIN-trace-v1","rev":1,"snapshot":"legacy-rule-bridge","scope":"its","facts":{"method_assigned":true,"parent_link":true}}` to `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/resources.py --db "$RESOURCE_DB" evaluate`. Supply the observed fields. The checker derives `method_documented` and then `two_checks_complete`. If the method record is missing, report UNKNOWN and request the observation. Return the primitive inputs, ordered derivation, rule versions and each step’s edition and locator. Keep the snapshot and input pins for historical replay.

3. Select a NIST decision by its chapter and scope. For the chapter 2 individual check-standard chart example, check the historical mean and at least 100 historical values. For the chapter 6 time-ordered process stability assessment, check more than 100 independent observations, coverage of relevant variation, and stable location and spread. Carry the chosen locator into the result.

## Read an ECSS applicability matrix cell

For ECSS-E-ST-10C Rev.1 (15 February 2017), §7, Table 7-1, printed p. 39, preserve the product column, requirement row and literal mark. For an adopted matrix, select the resource below in snapshot `ecss-legend`, resource revision 1. For numbered marks, preserve the number and retrieve its comment from the same row. For example, `X1` selects the `X#` family and `//2` selects the `//#` family.

| Mark | Resource ID | Reading |
|---|---|---|
| X | R-ECSS-MATRIX-APPLICABLE | Applicable at this product type. |
| - | R-ECSS-MATRIX-NOT-APPLICABLE | Inapplicable at this product type. |
| // | R-ECSS-MATRIX-UNRESOLVED | Applicability awaits tailoring. |
| >> | R-ECSS-MATRIX-LOWER-PRODUCT | Applies to the lower product type. Its customer owns any necessary tailoring. |
| X# | R-ECSS-MATRIX-NUMBERED-EXCEPTION | Applicable except under the criteria in the matching comment. |
| //# | R-ECSS-MATRIX-NUMBERED-UNRESOLVED | Applicability awaits tailoring. Consult the matching comment for guidance. |

Use `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/resources.py --db "$RESOURCE_DB" get` for the pinned scope before `evaluate`. A PASS means the reported interpretation matches the legend. For `//` or `//#`, keep the project decision open for the tailoring owner even after PASS. Report a wrong interpretation as FAIL and a missing observation as UNKNOWN. Comments clarify limits of applicability. They cannot modify the requirement. Keep the actual owner's decision and the original cell reference together in the project record.

### Look up an ECSS Table 7-2 address

1. Record the adopted edition, requirement ID and exact product column. For ECSS-E-ST-10C Rev.1 (15 February 2017), run `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/table72.py 5.2.2a "space segment equipment"`. The returned page and IDs identify this printed cell. An unrecognized address needs correction.

2. An `inventory_only` address supplies a locator. Consult the cited page for interpretation. A `blank_unknown` address has a verified blank mark. Return unknown applicability and retain the page. A dash carries its own meaning in the legend.

3. For a `tested_passage`, retrieve the selected IDs at the required resource revision and snapshot. At snapshot `ecss-matrix-exceptions`, revision 1, row 5.2.2a returns two resources. Subitem 1 checks the upper-layer trace source. Subitem 2 checks the lower-level requirements. Evaluate each subitem in its own scope using observed conditions. UNKNOWN from missing project facts identifies what to request.

4. Record the source, tested subitem, observations and result in the project handoff. The authorized project owner decides tailoring. A completed cell check records an interpretation only.

For Table 7-2 row 5.2.1b, space segment equipment, use the address record's `resource_pins` to replay the relevant branch. First request the supplier's lower-level engineering assignments. If at least one lower-level element is assigned, use `R-ECSS-MATRIX-5-2-1B-EQUIPMENT-ORDINARY`. If the assignment record confirms none, use `R-ECSS-MATRIX-5-2-1B-EQUIPMENT` for the comment exception. If assignment evidence is missing, report UNKNOWN and request it. Keep the resource revision and snapshot with the decision owner’s handoff.

## Look up private English rules and terms

1. Read the selected snapshot digest and edition from the authorized project's `.engineering-skills/private/issue9-selection.json`. Pin both for the draft. The private file `issue9-access.json` supplies the current recipient, purpose, grants and glossary/policy revisions. The lookup does not accept a caller-supplied database path or grant.
2. Send JSON on stdin to `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py lookup`. Supply project, recipient, purpose, edition, snapshot, locale (`en`), request_id and items. Each item takes its own ID, role, domain, context and either a term (including multiword forms) or unit ID. Batch related items for one request.
3. Read the returned source locators, senses, form conditions, alternatives and reference targets. Use the sentence context to decide which sense applies. A technical-term record requires the matching domain. A recommendation carries advisory status through its kind. A returned reference ID can be retrieved in a subsequent authorized query. Treat absent terms and multiple senses as distinct outcomes.
4. Each request revalidates the private digest and current rights. Do not retain or reuse result text across calls as an authorization cache. Repeat the lookup before reuse. An unreachable permission, corrupt snapshot, private pin mismatch or changed selection makes the affected lookup unavailable. The supported text-only workflow and independent common retrieval remain available if their own dependencies pass. Failure of common runtime verification blocks all commands launched through its helper.

For role-based discovery, supply a batch item with `rules_for_role: true`, role, domain, context and item ID. Matching curated rule IDs are limited to 64 per item. Batch role items with term or unit items in the same pinned request.

For curator verification before selection, use inspect-candidate with the same installed command and JSON request as lookup. The private candidate binding supplies the filename. The result carries review_candidate=true and cannot establish selection, qualification or publication.

## Query the ontology layer and explain a derived fact

Run every command as `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/ontology.py --db FILE COMMAND`. Read `kb/ONTOLOGY.md` under the bound runtime. All query commands are read-only. Every command needs `--db FILE` before the command; no command has a default database path. Report the file name of the database with the answer.

1. **Find an entity from a written form.** Query the view `entity_label` by `label` and `language`. Several rows with different `domain_id` values are several meanings. Select the meaning from the domain of the task and the context of the question. Report the other meanings as alternatives. Source: OntoLex-Lemon, https://www.w3.org/2016/05/ontolex/, section 3.4.
2. **Read a definition with its citation.** Query `entity_definition`. Return the definition, domain, authority and the source title, URI, edition and locator. The column `definitions` holds every definition of the meaning with its language tag (`[{"@value": "...", "@language": "fr"}]`, one for each language); return the definition of the language of the task. The column `examples` holds the examples in the same form. Prefer `domain_passage`, then `domain_reference`, then `general_reference`. A meaning with an empty definition carries a mark in `kb_meaning.definition_mark`, by default `obo:IAO_0000123` (IAO "metadata incomplete"), or a `kb_vocabulary_gap` row: report the mark and the source locator. `entity_definition` and `entity_label` hold current meanings only; a meaning with a past `valid_until` is history and stays in the table `kb_meaning`. An entity with several meanings has one definition per domain; report the definition of the task domain and name the others.
   If the entity or meaning is absent, search `statements` in the same KB alias by the exact term. The catalog CLI also supports `find TERM --method exact --kind definition`. Report a retrieved `definition` with the publisher edition and locator as a source definition. Check `scope_description` records when a source supplies a label or editor annotation. Read the record's `limits` field for the exact missing definition or source limitation. Keep the missing ontology entity or meaning link explicit in any ontology handoff.

3. **Answer a competency question.** Run `query "SELECT ..."` for one question, or `cq FILE` for a file of questions. Start the query from the words of the question. A `cq` block with a `-- question:` line reports `LOOKUP` when the SQL quotes answer content or a record that the question does not name; such a block proves that a record exists, not that the KB finds the answer. Read views: `passage_citation`, `entity_label`, `entity_definition`, `relation`, `fact_source_passage`. Derived facts are present only after a reasoning run; read `kb_reasoning_run` for its date and rule digest. Filter `origin='asserted'` to exclude derived facts, for example the transitive closure of a hierarchy. After a reasoning run, each class is a subclass of itself and of `owl:Thing` (OWL 2 RL rule scm-cls); leave these rows out of a superclass answer. SQLite accepts only result column numbers or names in the `ORDER BY` of a `UNION` query. Source: Grüninger and Fox 1995, https://www.eil.utoronto.ca/wp-content/uploads/enterprise-modelling/papers/gruninger-ijcai95.pdf, section 3.
4. **Explain a derived fact.** Run `explain FACT_ID`. Return each step: the triple, the rule ID and version, the premise facts and the source passages. An asserted fact can also have a rule: its validity ended and the rule derives it again. Cite `source_passages` for the current conclusion. Cite `historical_passages` for the earlier assertion and its dates only. Report `derivation.as_of`, each entry of `derivation.mismatches` and `derivation.incomplete`, and both sides of each entry of `conflicts` with its `freshness` and `mismatches`. State that the proof is one stored path. Do not count two passages with one `document_id` as independent support. The MCP tool `fact_record` returns the same `derivation` and `conflicts`. Every derivation ends in asserted facts that cite a passage. A `kb:violates` fact names the rule that found an inconsistency. Source of the rules: OWL 2 Profiles, https://www.w3.org/TR/owl2-profiles/, section 4.3.
   For a current answer, call the MCP tool `answer_goal` with the exact `triple`, when `list_kbs` names it for the KB. Give the date of the question in `as_of`. Without it, each stored record counts, `dated` lists the used records with a start or an end date, and `note` states the open validity: report both. Call `consult_case` with the observations of the task for every conclusion. Give each observation an `id`, a `triple`, its `origin` and its `evidence_id`, and give an assumption the origin `assumption`. Without the server, run `kb/consult.py DB OBSERVATIONS.json` through the same launcher. Continue with `page.next_offset` and `page.snapshot` until `page.has_more` is false. Report the status, both sides of `claims` and `contradictions`, each entry of `questions` (the facts that would complete a rule), each entry of `withdrawn` (the earlier conclusions that the observations no longer support), and each entry of `ended` and `inactive_rules`. An entry of `ended` or `inactive_rules` is no evidence. When `stored.agrees` is false, do not cite the stored fact as current.
5. **Check coverage before an answer.** Run `closure`, `coverage` and `structure`. Each of the three commands needs `--defects FILE` and writes each record of its defect lists to this file. An open occurrence, an untriaged candidate, a marked meaning (`marked_meaning`) or an entity without a meaning (`closure`), or a canonical form shared by two entities of one domain (`structure`) limits the answer. A document without recognition or without a candidate run (`coverage`) can hold terms that the KB does not know. A stale rule or an open superseded rule (`structure`) makes the derived facts stale. Report each limit that applies to the answer.
6. **Find the passages that name an entity.** Join `src_entity_occurrence` (resolved `meaning_id`) with `passage_citation`. Each row gives the passage locator and the offsets of the form. The `method` column gives the recognition method: `parser`, `pattern`, `statistical`, `language_model` or `manual`.
7. **Find the words of a lexicon and the translations of a sense.** The view `current_fact` holds the facts with the predicates `lime:entry`, `ontolex:canonicalForm`, `ontolex:writtenRep`, `ontolex:sense`, `ontolex:reference` and `vartrans:translation`. A query from a written form and a language tag to the entity uses the view `entity_label` (item 1). A query for the approved words of one lexicon joins `lime:entry`, `ontolex:sense` and `ontolex:reference`. A query for the translations of a sense reads the facts `vartrans:translation` of the sense in both directions. The query below returns the written forms of the entries of the lexicon `ex:lexicon-a` with the referenced entity. Replace `ex:lexicon-a` with the ID of the lexicon, and run the query with `query`. Source: OntoLex-Lemon, https://www.w3.org/2016/05/ontolex/, sections 3, 6.2 and 7.1.

```sql
SELECT w.object AS written_form, w.language, r.object AS entity_id
FROM current_fact e
JOIN current_fact c ON c.subject = e.object AND c.predicate = 'ontolex:canonicalForm'
JOIN current_fact w ON w.subject = c.object AND w.predicate = 'ontolex:writtenRep'
JOIN current_fact s ON s.subject = e.object AND s.predicate = 'ontolex:sense'
JOIN current_fact r ON r.subject = s.object AND r.predicate = 'ontolex:reference'
WHERE e.subject = 'ex:lexicon-a' AND e.predicate = 'lime:entry' AND e.origin = 'asserted'
ORDER BY 1, 3;
```

## Hand off the selected investigation

Match the current function and interface to the registered question and
evidence group. Keep exact identity requests short. For a missed term, inspect
the [local recovery receipts](../../docs/harness.md) and the original passage
behind the discovery locator. Keep method review separate from numeric
transfer. Supply only applicable cited claims to the domain assessment.
Record the missing original, failed read or remaining coverage on the affected
decision. Continue independent decisions under the current authority.

For design and failure investigations, derive questions before accepting a supplied list as complete. Read the current requirement, operating conditions, source revision and owner decisions for each interface. Identify the duty, the mechanism that could prevent it, the observable consequence and the check that distinguishes failure from normal operation. Record missing duties explicitly. For physical assembly inspect expected mating pairs even when a collision scan finds nothing. Check free insertion direction and remaining travel after adjacent components are fixed. Apply environmental checks only when exposure matters.

Resolve the project alias from the permitted catalogue before a batch. Distinguish an unavailable alias, a literal miss, an inaccessible original and exhausted applicable coverage. Reuse inspected originals. Compare method assumptions, material, geometry and operating conditions with the target. Record each mismatch and adaptation. An example can suggest a mechanism without establishing a dimension.

For each failure derive possible changes from the violated requirement, available adjustment, compatible existing parts and applicable source methods. Check effectiveness, assembly, adjacent interfaces, feasibility and verification. Recommend the best supported change within authority and give the selection reason. If none qualifies, preserve the failure, supported direction and exact missing fact. Record each decision with evidence as work proceeds. Preserve valid characteristics separately. Reconcile all duties with checks before delivery. Record repeated lookups, evidence reuse and manual intervention when observed.
