---
name: eng_sk_status
description: "Terminal: 0 model requests. Show project control settings and observations."
---

# eng_sk_status

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

Label saved project and session preferences, effective settings, and preview results separately. For a VPN check that stays on after `/eng_sk_vpn off`, name the policy file that sets `require_vpn`.

- `/eng_sk_status` — Read the current project control summary. Terminal: `eng_sk /eng_sk_status`.
- `ENGINEERING STATUS` — Read the current project control summary. Terminal: `eng_sk control 'ENGINEERING STATUS'`.
