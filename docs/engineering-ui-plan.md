# Engineering Skills local interface implementation plan

## Current server

The portable checkout supplies commit `4b991b6`. Local commit `2c248f5` applies both files from the `4f0d6ab` patch. The Git index matches both output object names in the diff. The archive supplies no commit object for `4f0d6ab`.

Server observations

1. [Catalog](../kb/mcp_catalog.py#L344) opens query-only connections and dispatches local reads and outbound futures. [Standard input and output](../kb/resource_mcp.py#L63) serves Model Context Protocol (MCP) version `2025-06-18`. The installed Python SDK `1.29.0` supports `2025-11-25`. [Provider imports](../kb/external_sources.py#L7) currently require RDFLib even for local SQLite reads. This computer lacks RDFLib.
2. [Catalog search](../kb/catalog_search.py#L21) supplies directed links, ordered premises and separate match and expansion lists. [Proof reader](../kb/reasoning.py#L375) supplies stored rule versions. The tracked records confirm the B2 result, the writing example and two immediate CIDOC premises. The supplied patch receipt supersedes the earlier NASA failure in the revised review.
3. The existing server sends final replies. Neither the review illustrations nor earlier tests supply session history.

## Proposition for implementation

The dependency order follows the data flow from dispatch to observations to rendering to end-to-end checks. Codex will write, review and correct this work on `ui/local-explorer`. The work excludes builds, database copies, writes, provider trials, publication and changes to other checkouts.


## 1. **Server shares the coordinator between browser and MCP**

**What**

One loopback process serves the browser and Streamable HTTP. The existing standard input and output command remains available.

**Why**

Agents and people need the same catalog behavior and observation boundary.

**Goal**

Both clients obtain the same results for the same arguments.

**Inputs**

1. Catalog tool schemas and the existing resource query.
2. Issuer transport specifications for [June](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) and [November](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), checked 14 December 2026.

**How**

1. Isolate the RDFLib import in the local file reader. Extract a context manager from `kb/mcp_catalog.py`. Keep SQLite work on its owning thread and let provider futures complete independently.
2. Add `kb/local_ui.py` and optional web dependencies in `pyproject.toml`. Use the SDK at `/mcp`, static assets at `/`, and a read-only browser tool endpoint. Check Host and Origin. Bind to `127.0.0.1`.
3. Pass caller arguments through the existing validator. Leave source selection to the caller. Omission retains the catalog default.

**Expected output**

The native launcher and an SDK client each initialize, list tools and query the tracked catalog. A foreign origin fails before dispatch.


## 2. **Explorer presents the result and its evidence**

**What**

One Explore screen combines the workbench and context trail in `kb/ui/`.

**Why**

A reader needs to inspect another record without losing the question, original result or graph origin.

**Goal**

Readers can trace both NASA relationships and two levels of the stored proof.

**Inputs**

1. Revised figures 4–9 and 12, original graph and trail workflows, and the five companion files.
2. [RDF triples](https://www.w3.org/TR/rdf11-concepts/#section-triples) and [OWL 2 Profiles, section 4.3](https://www.w3.org/TR/owl2-profiles/#Reasoning_in_OWL_2_RL_and_RDF_Graphs_using_Rules), checked 14 December 2026.

**How**

1. Keep all matches and linked records. Render resource goals, conditions, equations, passage summaries, statements and fact triples beside issuer links and locators. Collapse machine fields under Technical details.
2. Key records by catalog, kind, identity and revision. Draw directed links from source to target. Label premise order and separate direct evidence from support. Show rule versions from stored traces. Change depth locally. Preserve origin, selection history and the initiating request.
3. Retain incomplete outcomes. Allow explicit exact reads of known missing targets as separate operations with their own provenance. Never infer missing edges.

**Expected output**

Browser checks compare the B2 inputs and pressure, writing passage, NASA chain, citations and CIDOC premises against the same local records.


## 3. **Monitor draws each observed call and retains its log and reply**

**What**

Live activity and History share a per-request call graph and a chronological log. The inspector at `3f59aa2` shows events only. This revision adds graph navigation to [the inspector](../kb/ui/app.js) and [its layout](../kb/ui/style.css).

**Why**

A reader needs to see which tool the client called and which operations the tool reached. Timestamps alone cannot establish ownership. Knowledge base relationships and stored proof describe records separately.

**Goal**

A reader sees a running call, selects its source, inspects the corresponding events and opens the final reply without replay.

**Inputs**

1. The existing [session journal](../kb/local_ui.py) identifies the client type, tool, arguments, request, elapsed milliseconds, outcome and retained reply.
2. [Catalog search](../kb/catalog_search.py) and [provider dispatch](../kb/mcp_catalog.py) report source events and the start of link expansion to that request.

**How**

1. Draw the client-to-tool arrow for the selected request. Attach only the source operations and link expansion that its own journal reports. Group source events by operation and source. Never connect sibling operations by time or infer a provider network call from a lookup.
2. Refresh the graph with the existing activity feed. Show running and final tool states. Where the journal supplies only a start event, identify that observation without assigning an end time.
3. Let the reader select a node to open its log entries and retain that selection across updates. Keep the complete event list, unknown counts, unavailable replies and bounded history. Preserve original replies and the return path from Explore. Exclude private reasoning and separate processes.
4. Extend the gated Chromium and MCP test in `tests/test_local_ui.py`. Check actual edges before and after release, event selection in both views, final reply equality and the request count. Repeat browser parity and Host and Origin checks.

**Expected output**

Chromium shows the client, tool and catalog search during a paused local lookup. The completed graph adds the observed expansion. History presents the same relationships. Selecting nodes and reading the original reply issue no tool calls.


## 4. **Verification checks the local entry points and packages the changes**

**What**

Exercise the launch command, browser and MCP clients. Document the handoff.

**Why**

Leo needs a repeatable local review with evidence for the current checkpoint.

**Goal**

Local checks establish coverage and identify exclusions.

**Inputs**

1. Three tracked SQLite files and their initial SHA-256 values.
2. Existing focused tests and new `tests/test_local_ui.py` integration checks.

**How**

1. Exercise the native launcher and Streamable HTTP. Compare exact source reads and stored proof with the catalog.
2. Exercise browser selection, depth, technical disclosure, activity and history. Use an isolated fixture for partial responses. Check independent recovery and database hashes.
3. Review scoped diffs. Save local commits, patch ZIP checkpoints and a Markdown handoff with commands and test receipts.

**Expected output**

Each ZIP contains only scoped changes from the patch baseline. The handoff identifies commands, versions, results, limitations and commit subjects. No check implies author acceptance.
