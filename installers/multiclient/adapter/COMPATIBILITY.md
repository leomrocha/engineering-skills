# Client compatibility and evidence

“Documented” is a source claim about a client surface. “CLI fixture pass” means the pinned `skills` CLI wrote and verified files in a disposable project. “Client tested” requires launching that client and observing a fresh task-only result. These statuses are independent. No external client received an automatic activation claim from the current fixture suite.

| Surface | Documented project discovery | Setup target in package | Setup fixture | Client launch / task-only flow |
|---|---|---|---|---|
| Codex CLI | `AGENTS.md`, `.agents/skills` | `codex-cli` | Pass: official CLI install fixture; static `debug prompt-input` distinguished ON/OFF files | Installed at `/opt/codex/bin/codex`; no model task run, no activation claim |
| Claude Code CLI | `CLAUDE.md`, `.claude/skills` | `claude-code` | Pass: official CLI target installed and byte-verified in disposable project | Host executable unavailable; not launch-tested |
| Pi CLI | Agent Skills directories; `AGENTS.md` context files; project MCP configuration | `pi` | Pass: official CLI target installed and byte-verified in a disposable project | Current local qualification below; automatic retrieval, consumer use, complete accounting and checked delegation remain separate checks |
| OpenCode CLI | `AGENTS.md`; native and `.agents/skills` compatibility sources | `opencode` | Pass: official CLI target installed and byte-verified in disposable project | Host executable unavailable; not launch-tested |
| Gemini CLI | `GEMINI.md`; workspace `.agents/skills` alias | `gemini-cli` | Pass: official CLI target installed and byte-verified in disposable project | Host executable unavailable; not launch-tested |
| GitHub Copilot CLI | Project skills under `.github/skills`, `.claude/skills`, or `.agents/skills`; `.github/copilot-instructions.md` | `copilot-cli` | Pass: official CLI target installed and byte-verified in disposable project | Host executable unavailable; not launch-tested |
| Zed Agent | Agent Skills and `AGENTS.md` | `zed` | Pass: official CLI target installed and byte-verified in disposable project | Desktop host unavailable; not launch-tested |
| Kiro IDE / CLI / Web | `.kiro/skills`; `.kiro/steering` | `kiro` | Pass: official CLI target installed and byte-verified in disposable project | Kiro host unavailable; not launch-tested |
| Continue IDE | `.continue/rules`; CLI target `.continue/skills` | `continue` | Pass: official CLI target installed and byte-verified in disposable project | Continue host unavailable; not launch-tested |
| Cline | Cline skills, project rules | `cline` | Pass: official CLI target installed and byte-verified in disposable project | Cline host unavailable; not launch-tested |
| Cursor desktop / CLI | Cursor 2.4 release notes document Agent Skills; install paths/always-on startup were not qualified here | Not enabled in setup | Not run | Not launch-tested; cloud agent scope unknown |
| Codex Desktop / IDE | Codex project instructions/skills are a shared format; client-specific loading not tested here | Not separately selected | Not run | Not launch-tested |
| Codex Cloud | Project package can be present in repository context; session/attachment discovery not proven by this package | Not enabled | Not run | Not launch-tested |
| GitHub Copilot VS Code / coding agent | GitHub documents project Agent Skills and custom instructions | CLI target is not proof for these surfaces | Not run | Not launch-tested |
| ChatGPT web / mobile | No local project installation route is implemented | Unsupported here | Not run | Not tested |
| Aider | `CONVENTIONS.md` can be manually read or configured; no automatic Agent Skills workflow in this package | Unsupported here | Not run | Not tested |
| Other Skills CLI targets | CLI can write to its agent-specific paths; this package only exposes IDs in `clients.json` | Explicit known IDs only | Only rows recorded in test receipt count | Unknown clients rejected; no general discovery guarantee |

## Activation and approval boundary

The installer can verify paths and bytes only. A fresh client session or client-native reload is needed after project files change. Some clients advertise skills for automatic use; others require a user activation/permission step. The package does not add hooks, pre-approve tools, change client permissions, sign in, or infer that the selected skill was actually invoked.

## Sources checked

Official sources checked 2026-12-04 are listed with use and limits in [References](../REFERENCES.md). This table intentionally distinguishes the Skills CLI target mapping from each client's own runtime behavior.

## Local qualification on 2026-12-04

Current live validation covers Codex. Other client rows describe documented integration paths and earlier recorded evidence.

| Surface | Local version | Qualification | Local evidence or blocker |
|---|---|---|---|
| Codex CLI | 0.162.1 | LIVE PASS | Fresh clients ran the building brief, footing review, interface audit, unrelated task, missing-database and missing-provider cases. The OFF project skipped Engineering Skills while the second project stayed ON. Native resume preserved scope and carried forward the recorded review. A separate native session completed an internal structural handoff. The exact-file edit passed through a session-only write tool with the shell kept read-only. |
| Codex app-server stdio | 0.162.1 | LIVE PASS for the approved one-file edit | The model read the fixture and used a test tool constrained to the approved file and replacement. Shell access stayed read-only. The before-and-after hashes showed exactly one changed file. This covers the stdio test harness. |
| Claude Code CLI | 2.1.241 | STATIC ONLY | Version observed with isolated local state. The Skills CLI fixture checks installation. Live task receipts require a user-run client session. |
| Pi CLI | 0.84.4 | STATIC ONLY | Seven project skills were installed. Pi's offline RPC command list showed zero project skills in an unapproved fixture. Pi gates project skills behind project trust. See the Linux checks below for one-run approval and execution. |
| Pi CLI | 1.12.0 | LIVE PARTIAL | Project MCP `engineering-knowledge` connected with 23 tools. The Pi integration tests exercised lifecycle receipts, action tools, trust boundaries and the session view. One parent session recorded four child assistant usage records and `67,036` parent-plus-child tokens. |
| OpenCode CLI | 2.2.7 | STATIC ONLY | Version observed with isolated local state. The Skills CLI fixture checks installation. Live task receipts require a user-run client session. |
| Gemini CLI | Unavailable from version probe | STATIC ONLY | The Skills CLI fixture checks installation. The local client version probe timed out. |
| GitHub Copilot CLI, Zed, Kiro | Executable unavailable on PATH | STATIC ONLY | The Skills CLI fixture checks the target files. Client startup and task execution require the respective client. |
| Continue and Cline IDE | Unobserved | STATIC ONLY | The Skills CLI fixture checks target files. IDE startup and task execution require an IDE session. |
| Codex Desktop, IDE, and Cloud | Unobserved | BLOCKED | Each surface requires its own live session and task receipt. |
| GitHub Copilot VS Code and coding agent | Unobserved | BLOCKED | Each surface requires its own live session and task receipt. |
| Cursor desktop, CLI, and cloud | Unobserved | BLOCKED | Cursor CLI was unavailable on PATH. The adapter has no Cursor setup target. |
| ChatGPT web and mobile | Unobserved | UNSUPPORTED | The adapter has no installation route for these surfaces. |
| Aider | Executable unavailable on PATH | UNSUPPORTED | The adapter has no automatic installation or startup route for Aider. |
| Other Skills CLI targets | Unobserved | UNSUPPORTED | The adapter accepts only the client IDs in `clients.json`. |

### Installation and footing regression

1. Skills CLI 1.10.0 installed one and all seven skills through npx. The frozen lockfile restore reproduced each installed skill file and retained the lockfile bytes.
2. The project adapter installed one and all seven skills through the same pinned npx path. Each installation used one project runtime and one SQLite database. In a one-skill installation, Codex read Knowledge Search from the bound runtime. The adapter also adopted an existing seven-skill npx install from a committed repository snapshot and preserved the skill files in place. Frozen lockfile restore succeeded offline from the project runtime after the original source was moved aside.
3. The first live footing review routed to discussion and omitted SQLite. The replay routed the building-footing decision to the structural engineer in local retrieval mode, read `R-JRC-B2-PRESSURE` revision 1 in snapshot `structural-footing-b2`, and requested the missing jurisdiction, loading and site evidence. It kept the worked example's values separate from the project and kept all fixture files unchanged.
4. The interface audit replay called the structural router and named the architectural and mechanical handoffs. The audit and native resume kept their fixture files unchanged.
5. A Codex CLI session started with the ordinary footing-review prompt after repository-root npx installation, adoption and frozen offline restore. It selected the structural role in local retrieval mode, read the pinned pressure record, requested the missing inputs and preserved the fixture files.
6. The Codex Linux shell sandbox rejected a writable-file root while preparing protected directory mounts. The live `codex exec` exact-file case passed using a session-only MCP tool for the one approved file and replacement. The shell stayed read-only. The separate app-server stdio case passed with an equivalent exact-file tool. The audit fixture preserved every file.
7. Project activation is controlled by the managed instructions and binding. Use the reviewed project disable plan to turn it off. A session-only switch for the managed project setup is unsupported.

## Command control observations on 2026-12-20

| Surface | Operator or fixture observation | Remaining composer observations |
|---|---|---|
| Codex CLI, operator check | `@engineering-skills` selection PASS. `/eng_sk_` slash menu FAILED. | Inserted payload, hook delivery and end-to-end execution are UNKNOWN. |
| ChatGPT Linux desktop, operator check | `@engineering-skills` selection PASS. `/eng_sk_` slash menu FAILED. | Workspace skill picker, inserted payload and local handoff are UNKNOWN. |
| Codex CLI app-server 0.179.0, disposable profile | `skills/list` returned an unnamespaced project help sentinel and a namespaced plugin help sentinel. Exact-path skill disable and restore preserved the adjacent skill. A standalone project MCP configuration disabled knowledge tools while all six actions tools remained available. | This fixture exercised the app-server list and controls. Composer selection and delivery are UNKNOWN for this fixture. |
| Codex desktop project chat | Project layout is the selected local distribution path. | Visible prefix, selection, submission and assistant turn are UNKNOWN. |
| ChatGPT web | The package supplies individual workspace skills, a skills-only plugin and the Markdown card. | Workspace access, picker discovery and typed prefix are UNKNOWN. |

The operator observations record plugin selection and slash menu visibility as separate checks.

## Codex SessionStart qualification on 2026-12-21

The local session-start verification used Codex CLI `0.179.0` and a loopback-only test server with a fixed synthetic response. It did not use an account or external service.

| Surface and condition | Observed router-body injection | Qualification |
|---|---:|---|
| Project hook, untrusted | 0 | PASS for untrusted-hook suppression in the fixture |
| Plugin hook, untrusted | 0 | PASS for untrusted-hook suppression in the fixture |
| Project hook, trusted | UNKNOWN | No trusted host request receipt |
| Plugin hook, trusted | UNKNOWN | No trusted host request receipt |
| Codex desktop | UNKNOWN | No desktop request receipt |
| Direct adapter | Adapter output verified | Does not establish host delivery |

The project-owned SessionStart hook is the preferred route for the current Engineering Skills installation. This preference does not change the host delivery statuses above. Verify delivery from a request containing the router text and expected digest. The local handler itself makes zero model requests.

## Pi observations on 2026-12-25

Pi `0.75.5`, Node `26.4.0`, macOS. The host had its own home, configuration and session folder, and the option `--offline`. The model answers came from a synthetic server on 127.0.0.1. `tests/test_pi_execution.py` and `benchmarks/pi_execution.py` repeat the observations.

| Subject | Static check | Simulated run | Real host |
|---|---|---|---|
| Tools of the action service | The contract gives the name and the schema of each tool. | Tool calls to the service without Pi | Pi sends the 8 tools to the model and runs an inspection, 3 calculations and a recovered request. |
| Conditional context | None | `eng_sk hook` without Pi | The outgoing request holds the context after its prompt. Ordinary conversation holds none. |
| Trust of a project runtime | None | `launch.py --binding` without Pi | No approval: no code of the project runtime ran. Approval: one run only. The RPC mode asks the user. A binding that the model wrote after the start did not run, also with `--engineering-trust`. An approved runtime did not run after a change of its runner or of one of its files. |
| Trust of `.pi/extensions` and `.agents/skills` | None | None | Pi `0.75.5` loads both without a question. `--no-extensions --no-skills` stops both. |
| States, calls and cost in the view | None | Invented session files | Complete, cut, refused, stopped, waiting and equal prompts, and one compaction |
| Model selection | None | None | 2 synthetic models. The view names the model of each request. |
| Receipts of `agent_settled` and `tool_completed` | None | Invented session files | Pi `0.75.5` has no event `agent_settled` and gives no `durationMs` and no `parentToolCallId`. The view gives `settled: null`, and the receipt of a tool holds `null` for both values. |
| Real model, another Pi version, Linux, the terminal screen of Pi | None | None | Not run |

The earlier static check of Pi `0.84.4` used another computer. On Linux with Node `24.11.1`, the installed Pi `0.84.4` and the extension ran the three calculations against the local synthetic server. Pi included the project skill with `--approve` and excluded it with `--no-approve` or `--no-skills`. The test used a disposable project. A stopped tool call left an interrupted result. Pi recorded the abort as `error` with the message `This operation was aborted`. The view preserved the host's stop reason and later read the verified result from the journal.

## Current Pi qualification

Pi `1.12.0` registered the project-scoped `engineering-knowledge` MCP server from `.pi/mcp.json`. `pi mcp list --json` reported the server `connected`, with no errors and 23 exposed tools. A `list_kbs` call returned four knowledge-base entries. The Pi extension recorded `agent_settled` and finalized `tool_completed` receipts. `tests/test_pi_execution.py` exercised those receipt states, trust boundaries and parent-session child-usage projection. The recorded parent-session view contained four child assistant usage records and `67,036` parent-plus-child tokens.

This qualification does not establish automatic retrieval selection, a retrieved result's consumption by an ordinary task, complete usage accounting, or a checked Engineering Skills delegation through a Pi child. The delegation action-service interface remains absent. The trusted operator terminal prepares an assignment and checks its return with `eng_sk delegate --check`.
