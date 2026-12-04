# Client compatibility at this review gate

Only Codex CLI is implemented and tested in this candidate. “Documented” means the client has a public discovery mechanism; it does not mean this adapter was tested there.

| Client | Startup/skill mechanism | Status |
|---|---|---|
| Codex CLI | Project `AGENTS.md`; skills CLI agent target `codex` | Setup and installed calls tested; live agent run blocked before response by HTTP 401 due to missing auth in the empty disposable CODEX_HOME (receipt below) |
| Codex Desktop / IDE / Cloud | Host-specific behavior was not separately verified | Untested/unknown; no adapter qualification |
| Claude Code | skills CLI can select agent targets; native startup behavior not tested | Tooling target documented; downstream adapter untested |
| Pi | skills CLI may install skills; native discovery not tested | Tooling target not qualified; downstream |
| OpenCode | skills CLI may install skills; native discovery not tested | Tooling target not qualified; downstream |
| ChatGPT web / mobile | No local project `AGENTS.md` installation test | Unsupported by this adapter |
| GitHub Copilot VS Code / CLI / cloud | Not individually tested | Downstream; not implemented |
| Cursor desktop / cloud | Not individually tested | Downstream; not implemented |
| Gemini CLI | Not individually tested | Downstream; not implemented |
| Cline | Not individually tested | Downstream; not implemented |
| Zed | Not individually tested | Downstream; not implemented |
| Kiro | Not individually tested | Downstream; not implemented |
| Continue | Not individually tested | Downstream; not implemented |
| Aider | Not individually tested | Downstream; not implemented |

The skills CLI agent list is a tooling capability, not proof that every listed client loads the project startup file. No client other than Codex CLI may be considered qualified from this matrix.
