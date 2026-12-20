# Build local Engineering Skills marketplaces

From the existing Engineering Skills checkout, use `uv run --no-sync python -B installers/native/build.py HOST DESTINATION`. Use `codex` or `claude` for `HOST` and an unused directory outside the checkout for `DESTINATION`. The command stages the host’s plugin manifest, the router and shared skill instructions, and its MCP registration. It writes no client configuration. For `claude`, the command also writes `hooks/hooks.json` and `hooks/session_start.py`: at each session start, Claude Code runs the script through the same `uv` launch as the MCP registration, and the script adds the text of `skills/engineering-router/SKILL.md` to the session context. The Codex plugin has no session start hook.

The MCP registration launches the existing Python environment through `uv run --no-sync --offline --no-cache`. The launch uses no persistent uv cache or network package resolution. The MCP registration runs the current Engineering Skills checkout in place. Its launcher looks for a project runtime binding in the client’s current directory and its ancestors. A project binding selects the same common runtime for either client. Without a project binding, the launcher uses the official databases from the source checkout. Keep the source checkout accessible. Keep database and private edition permissions at their existing paths.

Plugin format references are the [Codex plugin documentation](https://developers.openai.com/codex/plugins) and the [Claude Code plugin reference](https://code.claude.com/docs/en/plugins-reference). Use each host’s own installation scope and plugin controls. Host acceptance requires a successful native installation and observed MCP calls from the installed plugin. A generated marketplace plus a direct MCP stream verifies only its package and shared entry point.

## Choose the Codex command discovery layout

The project layout copies the command entries under `.agents/skills/` through the reviewed project installer. For an existing code-only binding, stage a project upgrade with `--command-skills`. The ordinary native marketplace carries the engineering procedure skills. Use `--command-skills` on the Codex marketplace builder only when selecting the separate plugin layout. Use `--no-command-skills` on the project upgrade to remove its owned command entries before switching layouts. The installer preserves unrelated skills and lock entries.

The marketplace builder adds the prompt hook only with the explicit `--prompt-hook` option. Select one hook owner for the project. Open a new client session or reload and record the actual prefix and picker observations.

For the ChatGPT workspace files and local terminal handoff, see [ChatGPT command guidance](../../docs/chatgpt-controls.md).
