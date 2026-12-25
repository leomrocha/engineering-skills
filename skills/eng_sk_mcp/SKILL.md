---
name: eng_sk_mcp
description: "Terminal: 0 model requests. List and inspect MCP servers, or change permissions."
---

# eng_sk_mcp

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_mcp list` — Show Engineering Skills MCP permissions. Terminal: `eng_sk /eng_sk_mcp list`.
- `ENGINEERING MCP LIST` — Show Engineering Skills MCP permissions. Terminal: `eng_sk control 'ENGINEERING MCP LIST'`.
- `/eng_sk_mcp status engineering-actions` — Show the selected server's permission. Terminal: `eng_sk /eng_sk_mcp status engineering-actions`.
- `ENGINEERING MCP STATUS engineering-actions` — Show the selected server's permission. Terminal: `eng_sk control 'ENGINEERING MCP STATUS engineering-actions'`.
- `/eng_sk_mcp enable engineering-actions` — Allow requests to the selected server. Terminal: `eng_sk /eng_sk_mcp enable engineering-actions`.
- `ENGINEERING MCP ENABLE engineering-actions` — Allow requests to the selected server. Terminal: `eng_sk control 'ENGINEERING MCP ENABLE engineering-actions'`.
- `/eng_sk_mcp disable engineering-actions` — Block requests to the selected server. Terminal: `eng_sk /eng_sk_mcp disable engineering-actions`.
- `ENGINEERING MCP DISABLE engineering-actions` — Block requests to the selected server. Terminal: `eng_sk control 'ENGINEERING MCP DISABLE engineering-actions'`.
- `/eng_sk_mcp enable engineering-actions --host` — Preview enabling the selected MCP server in the host. Apply through the terminal menu. Terminal: `eng_sk /eng_sk_mcp enable engineering-actions --host`.
- `ENGINEERING MCP ENABLE engineering-actions --host` — Preview enabling the selected MCP server in the host. Apply through the terminal menu. Terminal: `eng_sk control 'ENGINEERING MCP ENABLE engineering-actions --host'`.
- `/eng_sk_mcp disable engineering-actions --host` — Preview disabling the selected MCP server in the host. Apply through the terminal menu. Terminal: `eng_sk /eng_sk_mcp disable engineering-actions --host`.
- `ENGINEERING MCP DISABLE engineering-actions --host` — Preview disabling the selected MCP server in the host. Apply through the terminal menu. Terminal: `eng_sk control 'ENGINEERING MCP DISABLE engineering-actions --host'`.
