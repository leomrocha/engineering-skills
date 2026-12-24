# Engineering Skills browser and MCP monitor · implementation plan

[Engineering Skills](../README.md) › [Sources, validation and direction](../DOCUMENTATION.md#sources-validation-and-direction)

## Current behavior and scope

Codex checked the clean branch `ui/local-explorer` at `951d47a757e33010cd35cff0cd3e2408bde56658` on 14 December 2026. All three database digests matched the previous receipts. [Home](../kb/ui/index.html) lists catalogs without browse actions. [Catalog search](../kb/catalog_search.py) appends matches in source and type order. [Resource discovery](../kb/resource_store.py) uses full tokens or exact fields. The local coordinator returned 25 hits for `foot` but no resources and zero for `foot press`. All four example IDs resolved here. These observations cannot determine what failed on Leo’s installation.

Leo assigns green to user actions and purple to actual Model Context Protocol (MCP) activity. One server, coordinator, graph renderer, reader and journal support both destinations. Green starts at Home and permits browsing, searching and inspecting the reader’s own queries. Purple starts at MCP Live or History. It accepts no independent KB search. Its query, results, record, graph and proof all belong to a specific observed request. Browser actions never appear as agent calls. The earlier server and monitor plan remains in Git at the starting commit.

## Inputs and standards

1. Original 17-page review and companion Graph workbench and Context trail workflows. Pages 1 and 17 define scope and review choices. Pages 2–16 map to the checks below.
2. Revised 12-page review and five companion files. Pages 1–3 supply the content hierarchy, evidence boundaries and historic NASA failure. The current NASA read supplies both links and three citations.
3. [MCP June transport](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) and [November transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) govern HTTP sessions, negotiation and loopback checks. Keep the native stdio command. Distinguish session identity from a request number. Display no bearer session tokens.
4. [SQLite FTS5 section 5.1.1](https://www.sqlite.org/fts5.html#the_bm25_function) describes length normalization. Separate indexes have different statistics. Compute a single BM25 ranking over the direct result set for each query, with positive inverse document frequency, saturation 1.2 and length coefficient 0.75. Keep source scope and linked evidence independent of rank.
5. [RDF triples](https://www.w3.org/TR/rdf11-concepts/#section-triples), [OWL rule semantics](https://www.w3.org/TR/owl2-profiles/#Reasoning_in_OWL_2_RL_and_RDF_Graphs_using_Rules) and [WCAG 2.2](https://www.w3.org/TR/WCAG22/#dragging-movements) guide directed labels, stored premises and alternatives to dragging.

## Implementation and acceptance checks

The dependency order follows catalog access, result identity, graph and reading controls, observation, then browser verification. Each point states the entry, current gap, intended action, evidence and check. Codex will make local commits only.


## 1. **Home opens each knowledge base without a search**

**What and why**

Green Home replaces passive labels with catalog entries. A reader can start without knowing a term. Original pages 1, 2, 7 and revised page 12 supply the entry workflow.

**Inputs and actions**

1. Use `list_kbs` and fixed read-only projections in the shared coordinator. Page through stable record identities by available kind. Count actual rows. Distinguish an empty catalog, an unreadable catalog and an unavailable record.
2. Open a selected identity through the existing exact resolver and link expansion. Preserve source, kind, page and scroll position. Return to Browse without another lookup.

**Expected output and check**

From a fresh Home page open Engineering, Ontology Engineering and Controlled Language. Select an actual record in each with the search box empty. Test page changes, Back, empty and unavailable sources.


## 2. **Shared search ranks partial terms**

**What and why**

Green Search owns the editable query. Purple shows the original query and its supplied source list. Original pages 2, 4, 9 and 11 require readable results. Full keyword tokens omit partial resources.

**Inputs and actions**

1. Extend `search_kbs` in `kb/catalog_search.py` with partial candidates from existing read-only fields. Keep legacy keyword, substring, aliases, exact IDs, pinned revisions and private-source checks. Match all space-separated fragments. Keep the existing default and every named source.
2. Rank the union of direct matches after source collection, including available provider rows. Resolve ties by identity. Never prune or rerank the linked list. Show matching excerpts and retain every page.
3. Preserve exact source tools and browser/MCP parity. Do not create an index or write a database.

**Expected output and check**

Find footing records with `foot` and `foot press`. Repeat to compare rank and ties. Check exact ID, no match, errors, all-local and explicit sources, incomplete sources and a reference BM25 calculation.


## 3. **Green workbench exposes graph controls**

**What and why**

Original page 2 and revised pages 5–6 require navigable neighborhoods. The current column diagram lacks a viewport, hover and selectable edges.

**Inputs and actions**

1. Enter from Browse, Search or an example. Draw radial nodes and directed, named edges from the actual `links`. Distinguish origin ring, selection, preview, unavailable target and no links. Keep matches and linked records accessible separately.
2. Preview on pointer entry and restore on exit. Select a list item or node to pin it. Select an edge to read both endpoints. Support drag, directional buttons, zoom and Center viewport. Expand a single branch or increase depth. Keep existing positions stable.
3. Open as origin and restore earlier origin, focus and viewport on Back.

**Expected output and check**

Start without a term, follow a real chain two levels, inspect an edge, move the viewport, change origin and restore it. Verify preview and selection independently.


## 4. **Purple Context trail keeps the MCP request**

**What and why**

Original page 9 and revised pages 7–9 show record reading within a context. The existing inspector sends every reply into the same green workspace.

**Inputs and actions**

1. Start in purple Live or History, select the observed MCP request and open its retained result. Keep query, outcome, source context, event, and route visible beside the reader. Keep green state independently.
2. Open the graph, a statement or a passage. Toggle Technical details without hiding the citation. Return to the exact source request. A separate exact read of a named unresolved target must carry a later-read label. Never replace the original.

**Expected output and check**

Trace NASA, a source and a passage from retained replies. Return to the same event and original green query. Exercise the historical missing-target state with a labeled fixture.


## 5. **Purple dense graph distinguishes neighbors**

**What and why**

Original page 16 needs distinct endpoints despite identical titles. Some existing passage titles repeat.

**Inputs and actions**

1. Use the same graph and keyed record list for a retained MCP result. Show KB, kind, locator and revision for disambiguation. Keep full identities in Technical details. Support incoming and outgoing edge selection and branch expansion.
2. Keep all rows reachable when the canvas shows only the current neighborhood. Restore previous graph state from the trail.

**Expected output and check**

Open two distinct same-title records in real evidence and a synthetic dense case. Verify endpoint identity, expansion and return.


## 6. **Home examples open exact content and sources**

**What and why**

Revised pages 4, 7 and 9 require the B2 inputs, result, writing example and citation before metadata. The old cards depended on search success.

**Inputs and actions**

1. Resolve each card directly against its current KB and identity. Use its pinned revision when applicable. Attach lookup errors to the card and keep other cards usable.
2. Present actual scope, source, units, equation, example and available checks. Keep IDs, raw values and hashes behind Technical details.

**Expected output and check**

Use the ordinary launch command and fresh pages for all four examples. Verify the B2 publisher link and page, language passage and closed disclosure. Simulate one missing record and open another.


## 7. **Both readers inspect stored proof**

**What and why**

Original pages 6 and 13 and revised pages 5–6 require rule revision and ordered premises. Execution logs cannot establish an inference.

**Inputs and actions**

1. Follow premise links in recorded order from the selected conclusion. Preserve each missing position. Use the existing proof reader for explicit additional evidence and show the rule revision and available citations. Keep separate derivations distinct when supplied. The tracked trace schema keys one rule per fact.
2. Keep the record visible when proof is absent. Restore the green graph or purple request without replay.

**Expected output and check**

Follow the custody conclusion through two levels in both contexts. Check premise order, citation, no-proof and missing-premise states. Compare with underlying stored evidence.


## 8. **Live displays observed operations by caller**

**What and why**

Original pages 3 and 10 and revised page 11 require a live observer with timing and event navigation. The journal already draws calls but lacks pause, scoped session display and observation time.

**Inputs and actions**

1. Keep the green route for the reader’s requests. Purple lists only actual HTTP MCP calls. Use the SDK session identity when available, request identity, query, source list and server times. Preserve compatibility for unscoped requests.
2. Show server, last observation in UTC, call graph, timing, node selection and exact event. Draw only recorded ownership. Display start-only observations as such. Pause display without affecting work. Mark current state unknown on disconnect and retain the last observation.

**Expected output and check**

Gate a local HTTP MCP lookup. Select a live source, pause, release, resume, disconnect and reconnect. Check exact events, scoped duplicate request numbers, final outcomes and green activity.


## 9. **Each workspace preserves mixed results**

**What and why**

Original pages 4 and 11 and revised page 10 require usable records alongside incomplete sources. A missing response cannot establish zero matches.

**Inputs and actions**

1. Use source outcomes, delivered counts, gaps and requested versus selected sources from the original reply. Keep successes open beside errors and make all rows reachable.
2. Show separate diagnostics only under their own observed request. Preserve the purple trail and green search independently.

**Expected output and check**

Exercise a local unavailable alias and labeled mixed and timeout fixtures. Compare incomplete zero delivered rows with a completed no-match reply.


## 10. **History locates an exact log event**

**What and why**

Original pages 5 and 12 require time and session navigation. Existing free text omits time intervals and exact event observations.

**Inputs and actions**

1. Search each caller’s retained activity by UTC interval, session, request and event. Display actual retained coverage separately from the chosen range. Show event message, recorded time and browser observation time.
2. Preserve range and selection through the reply route. Distinguish empty history, no matching event, missing original and disconnected observer.

**Expected output and check**

Find an actual MCP call by session and time. Inspect an event and restore it after opening its reply. Repeat in green for an own query.


## 11. **Inspector opens retained replies without replay**

**What and why**

Original pages 5, 12–13 and revised page 10 require the original result and evidence. A fresh lookup cannot substitute for it.

**Inputs and actions**

1. Read retained arguments, reply and outcome using the existing journal endpoints. Open the exact retained revision. Keep the original visible if a record or proof cannot open.
2. Keep explicit later reads separate. Restore the query, result list, graph and event on return.

**Expected output and check**

Compare the original structured reply with the SDK response and count requests before and after inspection. Verify missing replies and unavailable evidence independently.


## 12. **Cross-screen tests and local launch**

**What and why**

Original pages 7–8 and 14–15 and revised page 12 join the workflows. Green Home, Browse, Search and own activity stay separate from purple MCP Live, History and original replies. Labels distinguish stored relationships, proof and observed calls independently of color.

**Inputs and actions**

1. Apply the scoped diff to a clean Git checkout at `951d47a`. Use Linux or Linux under Windows with the tracked KBs, Python 3.12 and uv. The environment owner can provision the declared UI requirements with `uv sync --extra ui` on a fresh installation. Agents install nothing. The existing shared environment needs no sync.
2. From the root run `uv run --no-project --offline --no-cache "$(command -v python)" -B kb/local_ui.py` with the prepared environment active. Open `http://127.0.0.1:8765/` and point the MCP client to `http://127.0.0.1:8765/mcp`. Keep native stdio independent.
3. Exercise the public entry points in Chromium and SDK tests. Capture actual screens. Verify Host, Origin, caller scope, exact reads, failure recovery, no replay, all three database hashes and patch replay. No database copy, build, external provider, benchmark or publication.

**Expected output and check**

Commit scoped changes and deliver the plan, handoff, test receipts, browser images and patch privately. Report unverified installation conditions separately. The checks do not establish Leo’s own acceptance.
