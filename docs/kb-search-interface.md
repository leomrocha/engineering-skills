# Knowledge-base search interface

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
| Loose (typo tolerant) | `typo` | Bounded typo-tolerant matching. |
| Semantic · unavailable | `semantic` | Disabled in this runtime because no fixed local encoder is available. |
| Hybrid · unavailable | `hybrid` | Disabled in this runtime because no fixed local encoder is available. |

The form submits `{term, mode, page_size, offset, sources?, kinds?, subject?, language?, media_types?, annotation_filters?}`. It sends `page_size` from 10 to 100 for local searches and omits pagination fields for external or live provider searches. `sources` combines the primary source selector and the comma-separated additional source field. `kind` becomes a one-element `kinds` array. The media type selector becomes a one-element `media_types` array. Semantic and hybrid modes remain local-only because the API reports semantic retrieval unavailable until a fixed local encoder is available.

Fact annotation filters include quantity name, case-sensitive unit, numeric minimum and maximum, quantity status, fact verification status, figure role, figure type and unresolved state. Numeric bounds require an explicit unit and apply to the same stored quantity row. An empty text term permits filter-only queries. The fact inspector shows grouped public quantity, geometry, source, figure, media, condition, verification and compatibility fields. The API omits private annotations and alias extensions from these groups. Stale or missing sidecars return an incomplete source status for annotation filters and do not provide fallback matches.

The indexed autocomplete field waits 250 ms after a keystroke and calls `search_autocomplete({term, limit: 8, sources?})` for terms of at least two characters. `AbortController` cancels the previous request when the query changes. A request serial check prevents an older response from replacing newer suggestions. The combobox exposes `aria-autocomplete`, `aria-expanded`, `aria-controls`, `aria-activedescendant` and a listbox. Arrow keys select a suggestion; Enter copies it into the query; Escape closes the list.

## Results, explanations and pages

The result list highlights query tokens in the title and excerpt using text nodes and `<mark>`. It displays `bm25` and `rank_score` when the API returns those fields. “How this matched” shows `match_explanation.mode`, `method`, `matched_fields` and `source_rank`. Each result offers `Open graph`, which selects the stored result node in the graph and expands its neighbors.

The API response page object contains `offset`, `page_size`, `has_more` and `next_offset`. The result page shows Previous results and Next results controls and preserves the query, filters and page offsets in an in-memory navigation trail. The UI limits offsets to the API's 0–400 range and asks the reader to narrow filters at the bound.

Large replies keep all graph records in graph state but defer linked-row DOM creation until the reader opens the Linked records group. Dense Canvas graph clicks use a 50-unit graph-coordinate hit radius. The synthetic 500-node regression checks the selected root's lazy neighbor request at the auto-fit zoom.

The source summary displays source outcomes, lexical status and semantic availability returned by the API. The Semantic and Hybrid options stay visible and disabled while the fixed local encoder is unavailable. The form and query-history controller block either mode before sending a request. The API can still report semantic status for other callers.

Search history stores up to eight local query/filter objects in the current browser tab's `sessionStorage`. A reader can rerun a recent query. External phrases are not added to browser history. Result page navigation keeps prior query offsets in the current result view. Failed requests retain the preceding result view and expose a Retry search control. Search and autocomplete request serials prevent stale replies from replacing current results.

## Local media previews and responsive controls

Image results with a local relative path show a small preview through the same-origin `/media?kb=ALIAS&id=ID` route. PDF results show a page-one preview in an iframe. Both previews read the existing local media reference; the UI does not fetch remote media URLs. The existing node reader continues to show the full image and document preview controls.

Search controls use explicit labels. The suggestions list and query history use named navigation regions. Search-result actions use native buttons. At viewport widths up to 760 CSS pixels, search controls, filters and result pages use a single-column or wrapping layout; wider viewports use a four-column primary search row and a responsive filter grid.

## Verification

`tests/bench_search_ui_browser.py` runs the actual `kb/ui/app.js` in Chromium with a loopback mock API, a generated PNG, and a generated PDF. It checks autocomplete debounce, combobox state, unavailable Semantic and Hybrid controls, request blocking for those modes, source/kind/subject/language/media and annotation filters, filter-only search, grouped fact annotations, highlighted text, score explanation, image and PDF result previews, result pagination and query navigation, direct graph launch, stale-response suppression, retry recovery, mobile layout, and zero external network requests. It uses no package downloads or external media.
