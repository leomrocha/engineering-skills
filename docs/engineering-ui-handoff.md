# Engineering Skills local interface

Codex ran the local server on 14 December 2026. Eight tests passed. Chrome and both Model Context Protocol (MCP) transports returned the same NASA search result. The checkout uses branch `ui/local-explorer` and application commit `31a627a`. The test processes have stopped.


## 1. **Run the local server**

For a clean baseline, apply the patch in section 3 first. On Linux, use the checkout root and a shared Python environment that already provides the `ui` dependencies. The offline command uses the executable that `command -v python` resolves. It cannot install missing packages or activate a project environment. The environment owner must supply the dependencies before launch.

Check the imports and versions, then launch the server.

```sh
uv run --no-project --offline --no-cache "$(command -v python)" -B -c 'import mcp, starlette, uvicorn; from importlib.metadata import version; print(*(version(p) for p in ("mcp","starlette","uvicorn")))'
uv run --no-project --offline --no-cache "$(command -v python)" -B kb/local_ui.py
```

Runtime requirements

1. Use Python `3.12` or later with the web dependencies in the `ui` extra of [pyproject.toml](../pyproject.toml). The extra declares `mcp==1.29.0`, `starlette>=0.37` and `uvicorn>=0.30`. This run used Python `3.12.16`, MCP SDK `1.29.0`, Starlette `1.6.0` and Uvicorn `0.52.1`. The local SQLite searches need no provider credentials. Only the local N-Triples reader needs RDFLib for that provider format.
2. Keep the three databases in the checkout at the paths in [the catalog](../kb/mcp-catalog.json). The server opens the catalog through the existing read-only coordinator. No build step precedes launch.
3. Open [Explore](http://127.0.0.1:8765/) on the same computer. To change the port, append `--port 8766` and use that port for both clients. Press `Ctrl+C` to stop the server.

Connection details

1. Select **Streamable HTTP** in the MCP client. Enter `http://127.0.0.1:8765/mcp`. Keep the local process running. A client that accepts an MCP URL in a TOML server entry can use this configuration.

```toml
[mcp_servers.engineering_skills]
url = "http://127.0.0.1:8765/mcp"
```

2. Request `list_kbs`, then call `search_kbs` with the following JSON arguments.

```json
{"sources":["engineering"],"access":"local","term":"R-SEH-VERIFY-READY"}
```

3. The existing separate standard input and output command remains available.

```sh
uv run --no-project --offline --no-cache "$(command -v python)" -B installers/native/launch.py mcp
```

Observation boundary

The monitor shows browser and MCP tool calls in this server. It excludes independent standard input and output processes, protocol handshakes and private agent reasoning. The process binds to loopback and checks Host and Origin. It has no login. Other local clients can read the same data and session logs. Use the server on a trusted computer. The browser polls every `400 ms`. Fast calls can finish between polls. History retains active calls and the last `50` completions. The server limits the combined UTF-8 reply text to `32 MiB`. It drops older replies first and labels unavailable originals. Restarting clears the journal.


## 2. **Inspect the browser workflows**

Review steps

1. Open **B2 footing applied ground pressure**. Read the reported `1.05 MPa`, `4.2 MN` load, `2 m` by `2 m` footing, equation and [Joint Research Centre report, §5.5.1](https://eurocodes.jrc.ec.europa.eu/sites/default/files/2022-06/1110_WS_EC2.pdf#page=152). Technical details contains the identifiers and representation digest. The result applies to the published example.
2. Open **Examples** and select the verification example. Increase depth to `2`. Follow **Depends on** to the verification plan and **Uses** to the requirement trace. Depth `3` includes the last source statement. Select any node to read it. **Make origin** changes the graph origin. **Back** restores the previous selection. The graph shows forward levels. The selected record lists incoming and outgoing links, including links within a level and cycles.
3. Open the custody example. Inspect two ordered premises and expand to depth `2`. **Read stored rule and proof** issues a separate exact read through the existing proof reader. It displays the stored rule version and supporting passages. The server runs no inference during this read.
4. Open **How to write clearly**. The passage supplies the phrase replacement and page. The reader displays its actual summary.
5. Search by term or identifier. Omitting a source list retains the existing all-local behavior. Request options accepts an explicit list of catalog names and the existing public provider arguments. An incomplete source leaves available matches readable. An explicit exact read of an unresolved named target keeps the original outcome.
6. Open **Live activity** while a client queries the shared server. Select a request. **Observed call graph** links the client to its tool and the tool to each source operation or link expansion that the journal reports. Select a node to highlight and open its log entries. The source node groups events for the same operation and source. The graph preserves the selection through completion. For expansion the journal reports only the start. The graph assigns no end time or inferred child calls.
7. Open **History**, find the request and select a graph node. Inspect the matching events and choose **Open original reply**. **Explore original records** opens the retained data without a second search. **Return to request** preserves the selection. Explore draws knowledge base relationships and premises. The monitor draws request activity.


## 3. **Apply the cumulative checkpoint on another checkout**

The full ZIP supplies `engineering-ui-final.patch`. The server ZIP stops at the intermediate server commit. Choose the full ZIP for the runnable interface. Do not apply both ZIPs. The full patch excludes the pre-existing bulk link fix, all databases, local settings, browser executables and test profiles.

Starting point

1. Start from `4f0d6abcf61afd794e274ad47741b73190884b83` or the matching tree. This computer had the portable `4b991b6` archive and the verified diff only. Local commit `2c248f52d59c8871dad8c865f8c762efe2395945` restores both output blobs from that diff. The diff omits the original commit metadata.
2. Use a clean checkout on that baseline. Extract the final ZIP outside the checkout. Set `PATCH` to the absolute path of `engineering-ui-final.patch`. The selected computer already contains the changes. The final ZIP contains one cumulative Git diff. The commands apply the changes to working files and leave the index and branch unchanged.

```sh
git apply --check "$PATCH"
git apply "$PATCH"
```

3. Run the commands in section 1. Git applies one diff, so it does not recreate the original commits. The verification used the same two commands on the four affected baseline files outside the checkout. A separate Git index then applied the diff to the full baseline tree and compared the resulting tree with the final commit. Neither check copied a database.

Source commits in order

1. `2894a0a` Plan shared local MCP explorer and monitor
2. `e85e8a6` Share the read-only catalog with loopback MCP and record tool activity
3. `f39bd6c` Connect the graph explorer, stored evidence and live request history
4. `3f59aa2` Document the local launch, MCP connection and verification results
5. `45370fb` Plan the observed call graph and event selection in both monitor views
6. `31a627a` Draw request call graphs and link selected nodes to journal events
7. Correct offline launch prerequisites and cumulative patch instructions

The ZIP lists all seven full hashes and exact subjects in `commits.txt`, including the commit that adds this revision of the handoff. [Implementation plan](engineering-ui-plan.md) identifies the files and issuer references.


## 4. **Repeat the checks**

Use the runtime dependencies plus Playwright and a Chromium executable. The test resolves the `CHROMIUM` environment variable first. Set it to a working executable when the system launcher cannot start Chromium. On this computer the test used Google Chrome for Testing Headless Shell `151.0.7922.34` in the temporary test directory. The system launcher pointed to a missing binary.

```sh
# For the selected computer. Elsewhere set CHROMIUM to your existing executable.
export CHROMIUM="$PWD/tmp/chrome-headless-shell-linux64/chrome-headless-shell"
PYTHONPATH=kb:tests uv run --no-project --offline --no-cache "$(command -v python)" -B -m unittest -v \
  test_multi_kb_search test_local_ui \
  test_mcp_catalog.Catalog.test_fact_search_without_form_tables_keeps_matching_fact_fields \
  test_mcp_catalog.Catalog.test_statement_search_accepts_exact_alias_without_a_type_axiom
```

Technical results

1. **Done.** The SDK negotiated `2025-11-25`. Direct HTTP and native standard input and output negotiated `2025-06-18`. The default port test listed `13` tools. The NASA request returned one match, two resource links and three source statements. The integration test compared full structured results across all three clients.
2. **Done.** The browser showed the B2 example with Technical details closed. The exact source agreed with the statement. The evaluation returned `PASS` and `1.05 MPa` for published inputs and `UNKNOWN` for missing inputs. The browser matched the writing passage. Every ordered premise in the custody trace agreed with the bulk links. The stored subclass rule had version `1`.
3. **Done.** A test gate paused a real local lookup. Chrome observed two edges before release. The MCP client called the search tool and the tool reached Engineering. Completion added the third edge to link expansion. History showed the same three edges. Selecting the source highlighted its start and outcome. The client, tool and expansion nodes opened their corresponding events. The test compared the final events and retained result with the SDK reply. Inspection kept the number of requests unchanged. A missing fixture alias and a separate browser-only missing-target fixture exercised partial display and later exact reads.
4. **Check found no change.** SHA-256 checks matched all three tracked databases before and after testing. See `database-checks.txt`, `tests.log`, `launch-receipt.txt` and `patch-checks.txt` in the final ZIP.
5. **Not done.** The checks exclude external provider access, database builds, benchmarks, public deployment and Leo’s own client configuration. No test checked publisher website availability or author acceptance.
