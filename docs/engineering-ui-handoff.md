# Engineering Skills local browser and MCP monitor

[Engineering Skills](../README.md) › [Architecture and implementation](../DOCUMENTATION.md#architecture-and-implementation)

The implementation agent implemented and tested the local interface on Linux on 14 December 2026. Branch `ui/local-explorer` contains the plan at `0ccfcfa` and the application and tests at `131b837`. The archive lists every commit through the documentation change in `commits.txt`. The tests stopped their server processes. The owner has not recorded acceptance.


## 1. **Select patches for the current checkout**

Use the existing repository and keep the three tracked SQLite files in place. Extract each required ZIP into a separate folder outside the repository. The examples use folders under `$HOME/Downloads` with the same names as the ZIPs without `.zip`. Adjust these paths for a different extraction directory. Run the commands from the repository root.

The workspace diff uses the file contents at `951d47a757e33010cd35cff0cd3e2408bde56658` as its baseline. The checkout branch and commit ID can differ. The command `git apply` edits working files and leaves `HEAD` and the staging area unchanged. It does not create the original commit IDs. Keep unrelated edits. If the checkout already contains the green Knowledge base and purple MCP activity changes from this workspace release, skip the patches and continue with section 2.

**A. The checkout already contains the previous UI patch**

If the checkout contains the changes from `engineering-ui-final.patch` in version 1 of the previous UI ZIP, apply only the workspace patch.

```sh
WORKSPACES="$HOME/Downloads/engineering-workspaces-951d47a/engineering-workspaces.patch"
git apply --check "$WORKSPACES" &&
git apply "$WORKSPACES"
```

**B. The checkout contains the original Proton repository at `4b991b6`**

Apply the bulk resource link fix, previous UI and workspace changes in order. The bulk-link ZIP calls the `4f0d6ab` diff `checkpoint.patch`. The previous UI ZIP supplies `engineering-ui-final.patch` in version 1. If the checkout contains only the bulk-link fix, start with the previous UI check after setting the paths.

```sh
BULK="$HOME/Downloads/engineering-skills-4f0d6ab-patch/checkpoint.patch"
UI="$HOME/Downloads/engineering-ui-final/engineering-ui-final.patch"
WORKSPACES="$HOME/Downloads/engineering-workspaces-951d47a/engineering-workspaces.patch"
git apply --check "$BULK" &&
git apply "$BULK" &&
git apply --check "$UI" &&
git apply "$UI" &&
git apply --check "$WORKSPACES" &&
git apply "$WORKSPACES"
```

Each check tests the working files before the corresponding change. If a command fails, stop and inspect the paths that Git reports. Earlier successful patches remain in the working files. Resolve the mismatch and resume at the first unapplied patch. Keep local edits and avoid forcing a patch or resetting the checkout.

**Verification**

The implementation agent checked the original ZIP contents and the full patch sequence from `4b991b6` with an isolated Git index. The implementation agent also checked the workspace patch alone against the previous UI files. Both paths reproduced the final commit tree. A separate text-only check ran the commands above with an unrelated change present. The three tracked SQLite files kept their original paths and SHA-256 digests. See `patch-checks.txt` in the workspace ZIP for the tree and file comparisons.


## 2. **Prepare the environment and launch the server**

Use a Linux shell, Git, uv and Python 3.12. On Windows use a Linux environment such as WSL and run the commands inside that environment. The implementation agent tested Linux only. Check that the active Python includes the `ui` dependencies in [pyproject.toml](../pyproject.toml). The offline launch requires the packages in advance.

For a new user-managed installation, the environment owner can use the following commands in the repository root with package access. This step resolves the project dependencies and the `ui` extra. Skip it for an existing prepared environment. The implementation agent installed no packages and did not test a fresh dependency installation.

```sh
uv sync --python 3.12 --extra ui
. .venv/bin/activate
```

Check the active environment and start one loopback server from the repository root.

```sh
uv run --no-project --offline --no-cache "$(command -v python)" -B -c 'import mcp,starlette,uvicorn; from importlib.metadata import version; print(*(version(p) for p in ("mcp","starlette","uvicorn")))'
uv run --extra ui python -B kb/local_ui.py --port 8765
```

The implementation agent used Python `3.12.16`, MCP SDK `1.29.0`, Starlette `1.6.0` and Uvicorn `0.52.1`. The UI extra requires `mcp==1.29.0`, `starlette>=0.37` and `uvicorn>=0.30`. The server opens the databases in [the catalog](../kb/mcp-catalog.json) through the existing read-only coordinator. The launch needs no database build.

Open [Home](http://127.0.0.1:8765/) on the same computer. Leave the terminal open. To change the port, replace `--port 8765` with another port, for example `--port 8766`, and update both addresses. Press `Ctrl+C` to stop. If an earlier screen remains, check the server command, branch and port, stop the previous server and reload Home. For a missing catalog, inspect **Refresh catalog** and the three paths in the catalog file.


## 3. **Connect an MCP client to the local server**

Choose Streamable HTTP and enter `http://127.0.0.1:8765/mcp`. A client that supports a TOML server entry can use this configuration.

```toml
[mcp_servers.engineering_skills]
url = "http://127.0.0.1:8765/mcp"
```

Call `list_kbs`. Then call `search_kbs` with these arguments.

```json
{"sources":["engineering"],"access":"local","term":"R-SEH-VERIFY-READY"}
```

The HTTP SDK negotiated `2025-11-25`. A stateless `2025-06-18` call also returned the same NASA result. The separate standard input and output client still negotiates `2025-06-18` through this command.

```sh
uv run --no-project --offline --no-cache "$(command -v python)" -B installers/native/launch.py mcp
```

The monitor observes tool calls in the shared server only. Independent standard input and output processes keep their own activity. The server binds to loopback, checks Host and Origin and has no login. Other local clients can see the data and journal. Use a trusted computer. The browser polls every `400 ms`. Fast calls can finish between polls. The server retains active calls, up to `50` completions and up to `32 MiB` of reply text in memory. A restart clears the journal. Session labels use a digest of the negotiated transport identifier. The browser never receives the transport token through the journal.


## 4. **Review the green Knowledge base workspace**

From Home, leave the search box empty. Open any KB, choose a collection and select a record. **Return to browse** restores the page and list position. In Engineering, select the second resource about a calculus. Preview a neighbor, select the resource neighbor and use **Expand branch**. Select a named arrow to inspect both endpoints. Drag the canvas or use the direction buttons. **Center viewport** fits the graph. **Open as origin** changes the neighborhood. **Back** restores the prior origin, selection and viewpoint.

Open each example on Home. B2 shows the reported `1.05 MPa`, `4.2 MN` load, `2 m` by `2 m` dimensions and the [Joint Research Centre source on PDF page 152](https://eurocodes.jrc.ec.europa.eu/sites/default/files/2022-06/1110_WS_EC2.pdf#page=152). **Read statement** opens the stored evidence. The writing example shows the phrase replacement. Technical details starts closed. The NASA example shows both resource hops at depth `2` and all three source statements at depth `3`. The custody example shows the ordered proof premises.

Search for `foot`, `foot press`, `ooting` or `ootin`. BM25 ranks the combined direct matches for each query across the requested sources. It uses occurrence counts, word lengths, positive inverse document frequency, saturation `1.2` and length coefficient `0.75`. The query retains legacy matches and adds partial matches for the bundled catalogs. Rank changes the display order only. The list separates linked evidence from direct matches. A new query uses all local sources unless the caller names sources. **My activity** and **My history** show browser calls on this shared local server.


## 5. **Review the purple MCP activity workspace**

Open **MCP activity** while an HTTP client calls the server. **Live activity** displays the caller, request, session, query, source outcomes and actual journal events. Select the source in **Observed call graph** or select a time under **Event timing**. The browser shows the recorded event and its first observation. The graph uses the journal’s ownership links. Link expansion supplies a start event only. **Pause display** leaves the server running. A disconnect retains the previous observation and marks current status unknown.

In **History**, enter the UTC range and a session label or event message. Select an event, **Open original reply**, then **Explore original records**. The purple reader keeps that request and outcome during navigation through records, relationships, citations and premises. **Return to request** restores the event and range. Switching to green restores the user’s separate view. A missing original cannot launch a replacement search. **Read exact target** and **Read stored rule and proof** explicitly issue separate browser reads. The result labels these later reads. The reader shows stored evidence only.


## 6. **Repeat the technical checks**

Use the prepared runtime plus Playwright and a working Chromium executable. The implementation agent used Playwright `1.62.0` and Chrome for Testing Headless Shell `151.0.7922.34`. Set `CHROMIUM` to the Chromium executable. Stop the earlier local server before the default-port check. Omit `UI_DEFAULT_PORT` to use an available port. The optional `UI_EVIDENCE` path collects Chromium screenshots.

```sh
export CHROMIUM=/absolute/path/to/chrome-headless-shell
export PYTHONPATH=kb:tests UI_DEFAULT_PORT=1 UI_EVIDENCE="$PWD/tmp/workspaces"
mkdir -p "$UI_EVIDENCE"
uv run --no-project --offline --no-cache "$(command -v python)" -B -m unittest -v test_workspace test_local_ui test_multi_kb_search test_mcp_catalog.Catalog.test_legacy_entry
```

The implementation agent ran the 17 distinct checks in three batches. The evidence archive includes all three console logs and 18 screen images. The main log includes an AnyIO memory stream cleanup warning during SDK teardown. All test assertions passed. The checks cover the local checkout. They do not establish the cause of the earlier failure of the owner, a fresh installation, Windows behavior or public endpoint availability. The implementation agent checked the publisher URL and opened the stored passage locally. No external provider call, benchmark, database build, publication or push formed part of these checks.
