# Knowledge-base search interface

[Engineering Skills](../README.md) › [Memory and knowledge](../DOCUMENTATION.md#memory-and-knowledge)

## Search controls

The search form sends local requests through the read-only `/api/call` endpoint. The primary row contains the query, one source selector, search mode and Search button. The filter panel contains record kind, subject, language, media type, page size and common fact annotation filters. The provider panel retains the source list, access level, public phrase and explicit DBpedia resource fields.

The search modes map to `search_kbs.mode` as follows:

| Interface label | API mode | Search behavior |
|---|---|---|
| Automatic | `auto` | Indexed automatic matching. |
| Exact ID or alias | `exact` | Exact identifier or alias matching. |
| Phrase | `phrase` | Phrase matching. |
| Prefix | `prefix` | Token prefix matching. |
| Substring | `substring` | Indexed substring matching. |
| Wildcard | `wildcard` | Wildcard matching. |
| Loose (typo tolerant) | `typo` | Typo-tolerant matching. |
| Semantic (vectors) | `semantic` | Order by the stored vectors only. |
| Hybrid (words and vectors) | `hybrid` | Vector rank joined with the rank of any subject word. |

The form submits `{term, mode, page_size, offset, sources?, kinds?, subject?, language?, media_types?, annotation_filters?}`. It sends `page_size` from 10 to 100 for each access choice. `sources` combines the primary source selector and the comma-separated additional source field. `kind` becomes a one-element `kinds` array. The media type selector becomes a one-element `media_types` array. Each mode goes to the server. Vector search is off until the operator turns it on, see [Search by meaning with local vectors](kb-vector-search.md). A source without a vector answer names the reason, for example `semantic-off`, in the source summary.

Fact annotation filters include quantity name, case-sensitive unit, numeric minimum and maximum, quantity status, fact verification status, figure role, figure type and unresolved state. Numeric bounds require an explicit unit and apply to the same stored quantity row. An empty text term permits filter-only queries. The fact inspector shows grouped public quantity, geometry, source, figure, media, condition, verification and compatibility fields. The API omits private annotations and alias extensions from these groups. Missing sidecars return an incomplete source status for annotation filters and do not provide fallback matches.

The indexed autocomplete field waits 250 ms after a keystroke and calls `search_autocomplete({term, limit: 8, sources?})` for terms of at least two characters. `AbortController` cancels the previous request when the query changes. A request serial check prevents an older response from replacing newer suggestions. The combobox exposes `aria-autocomplete`, `aria-expanded`, `aria-controls`, `aria-activedescendant` and a listbox. Arrow keys select a suggestion; Enter copies it into the query; Escape closes the list.

## Compact MCP inventory and evidence references

The MCP catalog preserves the full `list_kbs` response when callers omit `detail`. A caller can request a bounded inventory with `{"detail":"references","aliases":["engineering"],"limit":8}`. The compact response lists each selected alias with availability, supported record kinds and tools, source revision and impact kinds. It reports `coverage.requested`, `coverage.probed`, `coverage.available` and `coverage.opened` separately from search-match counts. An omitted `aliases` list selects the configured catalog aliases. An unavailable alias has `reason`, the text of the cause, and an `action` for this cause: a lock, damaged content, other tables, or an absent file. `limit` defaults to 80, and 0 selects every alias. The result envelope includes both `content[].text` and `structuredContent.result` and has a default limit of 81,920 UTF-8 bytes. `reply_bytes` sets another limit, and 0 means no limit. The byte limit can reduce the number of aliases in the page. Continue with the same inventory selection and `page.next_offset` plus `page.snapshot`; restart at offset 0 without the old snapshot after a snapshot error.

The MCP `search_kbs` tool preserves full responses by default. A caller requests compact references with `detail: "references"`, an exact `sources` list of distinct local aliases, of any length, and a query such as `{"detail":"references","term":"bearing clearance","sources":["engineering"],"page_size":10,"mode":"auto"}`. The compact route returns an explicit incomplete diagnostic when the source list is missing, invalid or outside local access, and it opens no database then. `reason` names the cause, `aliases` gives every configured alias, and `next_call` holds the tool and the arguments of a call that searches: with the valid names of the request, or with every alias when the request names none. When this reply is larger than its size limit, `aliases` and `next_call` hold the first aliases, `aliases_total` counts all of them, `reason` states both counts, and `next_lookup` holds the `list_kbs` call that lists every alias. A request text that fills the limit alone gets a reply without `next_call`. It does not use external providers or DBpedia. `page_size` defaults to 100 and has no upper limit, and 0 asks for every match. The complete JSON-RPC result envelope has a default limit of 163,840 UTF-8 bytes, measured across both MCP result representations. `reply_bytes` sets another limit, and 0 means no limit. The server cuts the page at complete rows, so the returned row count can be lower than `page_size`.

`excerpt` of a compact match holds the text of the record around the words of `term`: the statement, the summary of a passage, the subject, predicate and object of a fact, the page text, the media segments or the private content. A resource and a rule hold their text in `metadata`. `excerpt_size` sets the count of characters: 240 by default, and 0 for the complete text. `excerpt_total` counts the characters of the complete text when `excerpt` is shorter. A passage without a summary takes the text of its only page record with the same edition and locator, and `excerpt_from` names this record. The texts take no place of a reference: the server selects the references first, and then adds the texts, first match first. Without `reply_bytes` the texts can add 40,960 bytes to the limit. With `reply_bytes` the whole reply stays inside this value. When the size leaves out texts, `excerpts` gives `shown`, `total` and the `next_call` that returns each of them. `kb/excerpts.py` holds this step. `excerpt_size` changes no order, so a `snapshot` stays valid with another value.

A word that a source does not hold gets the nearest stored word. The matches of the corrected text come first with `match_explanation.corrected`, and `corrected` in the state of the source names each corrected word. A search with mode `phrase` uses the typed text only.

Each compact match retains its `kb`, `kind`, `id` and `revision`, with available metadata, source revision and match explanation. Its `expand` field names the exact tool and arguments for reading the full source record. Resource expansion includes the exact resource revision. Compact search defers linked-record bodies and link expansion. The caller follows `expand` only for evidence required by the task, then checks the exact source record, revision and citation.

Compact pagination preserves the query, filters, selected aliases and snapshot. Search offsets have no upper limit, and `page.total` counts all matches. A result with a snapshot continues through `page.next_offset` to the last match. A row that is larger than the envelope gives the diagnostic `reference-envelope-limit` with its lookup, and the page continues after this row. If a selected source reached a time limit, was cancelled, changed or is unavailable, the response exposes its source state with the reason, and `page.snapshot` is null. `page.next_offset` still leads on, and the next page then has `page.order` `not checked`: without a snapshot the order can change between two pages. A zero-match result supports absence only when all applicable selected sources completed the requested search.

The public MCP `impact` tool also accepts `detail: "references"`. The compact response preserves the root identity and exact root revision, dependent identities, paths and incompleteness marks. It defaults to 100 dependents and accepts any `limit`, and 0 asks for every one; the result envelope uses the limit of a compact search and accepts `reply_bytes`. A compact resource root requires `rev`. Continue only with a returned snapshot and `page.next_offset`. The traversal reads all dependents, and the pages reach each one. Omitting `detail` preserves the full impact response, which has no byte cap.

## Copy of each source

In a project with `.engineering-skills/storage.json`, each row of `sources` holds `copy` with the name of the copy, its revision and the reason. A source with the index `postgresql` takes the kinds statement, passage and fact, and the modes `auto`, `phrase`, `substring` and `exact`. Another value gives the outcome `incomplete`, and `reason` names it. `words` gives the count of each word rule, as for a file. `absent_fields` names the record fields that the server copy does not hold. [Choose the storage of a project](../kb/RESOURCES.md#choose-the-storage-of-a-project) describes the settings.

## Requests without a date

`find_rules`, `impact`, the record kind `rule` of `search_kbs` and the added written forms of a page search take no date from the clock. With `as_of`, a reply holds the records that are valid on this date. Without it, `as_of` is null, each active record keeps its place, and an ended record shows `valid_until`. The reply then has three more fields when a shown record has a date: `validity` with `NO_DATE_IN_QUESTION`, `dated` with the ID, `valid_from` and `valid_until` of each such record, and `dated_text`, a sentence with the end dates. A record without a date gets none.

## Results, explanations and pages

The result list highlights query tokens in the title and excerpt using text nodes and `<mark>`. It displays `bm25` and `rank_score` when the API returns those fields. “How this matched” shows `match_explanation.mode`, `method`, `matched_fields` and `source_rank`. The API also returns `match_explanation.warnings`, sentences on a unit in another case than the request, and `match_explanation.quantities`, the symbol, the full name and the text of each quantity of a fact. The compact reply keeps both fields. See “Quantities, sound marks and long terms” in `docs/kb-search-backend.md`. Each result offers `Open graph`, which selects the stored result node in the graph and expands its neighbors.

The API response page object contains `offset`, `page_size`, `total`, `has_more`, `next_offset` and `snapshot`. The result page shows Previous results and Next results controls and preserves the query, filters and page offsets in an in-memory navigation trail. It shows the total count. A further page and each entry of the trail send the `snapshot` of the first page. When the knowledge base changed between two pages, the server refuses the snapshot. The page then shows “The knowledge base changed. Restart the search.” with a button for the first page, and the earlier results stay.

Large replies keep all graph records in graph state but defer linked-row DOM creation until the reader opens the Linked records group. Dense Canvas graph clicks use a 50-unit graph-coordinate hit radius. The synthetic 500-node regression checks the selected root's lazy neighbor request at the auto-fit zoom.

The source summary displays source outcomes, lexical status and semantic availability returned by the API. The Semantic and Hybrid options send their mode to the server, and the summary shows the state `semantic` of each source with its reason.

Search history stores up to eight local query/filter objects in the current browser tab's `sessionStorage`. A reader can rerun a recent query. External phrases are not added to browser history. Result page navigation keeps prior query offsets in the current result view. Failed requests retain the preceding result view and expose a Retry search control. Search and autocomplete request serials prevent stale replies from replacing current results.

## Local media previews and responsive controls

Image results with a local relative path show a small preview through the same-origin `/media?kb=ALIAS&id=ID` route. PDF results show a page-one preview in an iframe. Both previews read the existing local media reference; the UI does not fetch remote media URLs. The existing node reader continues to show the full image and document preview controls.

Search controls use explicit labels. The suggestions list and query history use named navigation regions. Search-result actions use native buttons. At viewport widths up to 760 CSS pixels, search controls, filters and result pages use a single-column or wrapping layout; wider viewports use a four-column primary search row and a responsive filter grid.

## Stored proof of a fact

`facts`, `fact_record`, `search_kbs` and `impact` return the stored proof of a fact in the fact record. `origin`, `passage_id`, `valid_from` and `valid_until` describe the stored fact. For an asserted fact, they describe the assertion. `derivation` describes the trace of the last reasoning run. A fact can have both: an assertion outside its validity dates that a rule derives again.

A fact with a trace has these fields:

1. `derivation.rule_id`, `version`, `rule_passage_id`, `exceptions`: the rule, its passage, and each negated predicate with its description and passage. The conclusion holds only while no fact of the exception exists.
2. `derivation.run_id`, `as_of`, `round`: the run. The conclusion applies to the date `as_of`. Compare this date with the date of the question.
3. `derivation.premise_fact_ids`: the ordered premises. `search_kbs` follows them as `proof-premise-N` links. Read one premise with `fact_record`.
4. `derivation.proof_scope`: the database stores one path for each fact. Other derivations can exist, and the record does not name them.
5. `derivation.assertion_active`: `false` when the stored assertion is outside its validity dates and only the trace supports the fact at `as_of`.
6. `derivation.freshness`: `stale` when a rule version or a premise date of the proof differs from the run, or a fact that meets an exception came later. `mismatches` names each rule version with the `selected_version`, each premise with its dates, or each fact with a predicate of an exception that changed after the run. `current`: the run holds a digest of its assertions, and no such change exists. `unknown`: the run comes from an earlier version without this digest. A read runs no rule. Run `reason` to compute the proof again. A stored proof is no evidence for the current date: when `list_kbs` names `answer_goal` for the KB, this tool applies the rules to the current date and compares the result with the stored state (`stored.agrees`).
7. `derivation.incomplete`: the terms of the proof whose meaning has no definition at `as_of`, with `premise_fact_id`, `entity_id`, `meaning_id` and `mark` or `case_id`. `missing: completeness check` means that the database has no mark columns.
8. `inferred_support`: the passages of the premises and of the rules. It omits the passage of an assertion that is outside its validity dates.

`conflicts` lists each `kb:violates` fact whose premises include the fact or a fact of its proof. Each entry has the rule, all premises of the violation (`premise_fact_ids`) and the shared premises (`shared_premise_fact_ids`). Each entry also has the run date (`as_of`), `freshness` and, for a `stale` violation, `mismatches` and `mismatch_count`, as `derivation` does. A `stale` violation stays stored until the next run. The database stores no resolution policy, and the order of the list gives no priority. A record without `conflicts` has no stored violation. A contradiction between two source statements is a `contradicts` link of `statement_relationship`.

`mismatches`, `incomplete` and `conflicts` hold every entry. `mismatch_count`, `incomplete_count` and `conflict_count` give the totals. A compact reference (`detail: references`) has `metadata.derivation` with the rule, `as_of`, `freshness` and the count of marks, and `metadata.conflict_count`. Its `expand` call returns the full record.

Each citation has `document_id` and `edition_id`. Two citations with one `document_id` are editions or passages of one document. They are no independent confirmation. Two different `document_id` values do not establish independence: the ancestry stays unknown until a record states it.

A derived fact without `derivation` comes from a database without the trace tables.

## Impact query

The MCP tool `impact` and the command `kb/resources.py --db FILE impact` call one read-only function, `impact` of `kb/catalog_search.py`. The function lists the records that depend on one record of one knowledge base. A dependent stores a link to the record that it depends on.

The input is `{kb, kind, id, rev?, relations?, depth?, limit?, offset?, snapshot?, as_of?}`. `kind` is `statement`, `passage`, `fact`, `resource` or `media`. The function refuses the kind `private`: the command `private-impact` reads the references of a private record. `relations` is a list of link names. An unknown name gives an error that names the accepted names. Without `relations`, the function follows `depends_on`, `uses`, `verifies`, `applies_to`, `source-statement`, `asserted-passage`, `direct_attestations`, `inferred_support` and `proof-premise-N`, and no predicate of `statement_relationship`. `proof-premise-N` selects the premise links of each position. `depth` is a positive integer. `limit` defaults to 80 and has no upper limit, and 0 asks for each dependent. `offset` has no upper limit.

The function reads the incoming links of each level, with a visited set, to the last level. A caller of the Python function can stop the traversal earlier with `max_nodes` and `max_edges`. For a passage, it reads the facts of `kb_fact.passage_id` and of the active rows of `src_fact_passage`, the derived facts whose stored proof names the passage through a premise or a rule (`inferred_support`) and the facts of the reified occurrences of the passage. It keeps an attestation link only when the fact record lists the passage in `direct_attestations` or `inferred_support`. The passage of an expired assertion gives the link `asserted-passage` and no link `inferred_support`, also when a rule derives the same fact again. The SQL of each level reads only the links of the selected names. The function counts a link for `max_edges` after this check, and it applies `max_nodes` to the checked dependents only.

The reply contains `root`, `relations` (the followed set), `statement_predicates`, `depth`, `limits`, `dependents`, `unavailable`, `total`, `page` and `outcome` with `reasons`. Each dependent has `kb`, `kind`, `id`, `revision`, `record`, `depth` and `path`. Each link of `path` has `source`, `relation` and `target`, and `origin` and `verification_status` when the dependent stores them. `incomplete` lists the marks of a known unknown of the dependent with the missing part: a row of `kb_vocabulary_gap`, or a marked meaning of a term of a derived fact or of its premises. `path_incomplete` lists the records of the path with such marks. `valid_from` and `valid_until` give the stored validity dates. With `as_of`, `valid_until_passed` gives the end of validity of a dependent on the end date for a fact and after the end date for a resource. The reasons are `depth limit` (a record of the last level has a further dependent), `node limit of N reached` and `edge limit of N reached` (only with `max_nodes` or `max_edges`), `unavailable dependent records` and `more dependents remain; request the next offset`.

The function writes no row and builds no search index file. The query reads tables and no view, because `trusted_schema=OFF` on the MCP connection refuses the function `as_of_date()` in a view. The date `as_of` selects no other dependent. It adds `valid_until_passed` to a dependent.

Read `impact_kinds` on each alias in `list_kbs`. Only resources accept `rev`. Replay the response field `request` to preserve the default exclusion of statement predicates or the explicit selection. The `scope` field lists the relations for each kind. For example, `{"kind":"statement","id":"A","relations":["uses"]}` selects the statement predicate on the CLI. Add `kb` for MCP. Select `media-source-statement` and `media-source-passage` explicitly to find media.

While `page.has_more` holds, add `offset` from `page.next_offset` and `snapshot` from `page.snapshot` to `request`. Offset-only clients must restart at zero. A change to the query, its date or the database requires a restart. When `total_complete` is false, `total` counts only known dependents. Check `reasons` for depth, node and link limits, unavailable records and failed completeness checks.

## Verification

`tests/bench_search_ui_browser.py` runs the actual `kb/ui/app.js` in Chromium with a loopback mock API, a generated PNG, and a generated PDF. It checks autocomplete debounce, combobox state, unavailable Semantic and Hybrid controls, request blocking for those modes, source/kind/subject/language/media and annotation filters, filter-only search, grouped fact annotations, highlighted text, score explanation, image and PDF result previews, result pagination and query navigation, direct graph launch, stale-response suppression, retry recovery, mobile layout, and zero external network requests. It uses no package downloads or external media.

`tests/test_local_server_routes.py` starts the complete server of `kb/local_ui.py` with an invented knowledge base and no browser. It checks the calls of the page and of an MCP client, the activity list, the stored replies, the refused hosts and origins, and the byte ranges of `/media`. `tests/test_local_ui.py` and `tests/test_workspace.py` check the page in a browser. Without the package `playwright` they do not run, and the skip text says `not verified: the browser page`.

`tests/test_graph_exploration.py` checks the `impact` function on a fixture: depth limit, complete traversal, cycle, node and edge limits, link filter, pages, default link set, premise links and the marks of incomplete records. It also checks the depth limit with links of unselected predicates, an unconfirmed attestation candidate at the limit of dependents, and the `resource_link` rows of `depends_on`, `uses`, `verifies` and `applies_to` to one resource revision. `tests/test_mcp_catalog.py` checks the MCP tool schema, the dispatch and the command on a temporary file.
