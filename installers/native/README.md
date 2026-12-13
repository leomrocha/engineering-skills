# Build local Engineering Skills marketplaces

From the existing Engineering Skills checkout, use `uv run --no-sync python -B installers/native/build.py HOST DESTINATION`. Use `codex` or `claude` for `HOST` and an unused directory outside the checkout for `DESTINATION`. The command stages the host’s plugin manifest, the router and shared skill instructions, and its MCP registration. It writes no client configuration.

The MCP registration runs the current Engineering Skills checkout in place. Its launcher looks for a project runtime binding in the client’s current directory and its ancestors. A project binding selects the same common runtime for either client. Without a project binding, the launcher uses the official databases from the source checkout. Keep the source checkout accessible. Keep database and private edition permissions at their existing paths.

Plugin format references are the [Codex plugin documentation](https://developers.openai.com/codex/plugins) and the [Claude Code plugin reference](https://code.claude.com/docs/en/plugins-reference). Use each host’s own installation scope and plugin controls. Host acceptance requires a successful native installation and observed MCP calls from the installed plugin. A generated marketplace plus a direct MCP stream verifies only its package and shared entry point.
