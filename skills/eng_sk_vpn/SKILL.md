---
name: eng_sk_vpn
description: "Terminal: 0 model requests. Set or show the VPN confirmation requirement."
---

# eng_sk_vpn

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_vpn on` — Require confirmation for the research scope. Terminal: `eng_sk /eng_sk_vpn on`.
- `VPN CHECK ON` — Require confirmation for the research scope. Terminal: `eng_sk control 'VPN CHECK ON'`.
- `/eng_sk_vpn off` — Remove the optional confirmation preference. Mandatory policy still applies. Terminal: `eng_sk /eng_sk_vpn off`.
- `VPN CHECK OFF` — Remove the optional confirmation preference. Mandatory policy still applies. Terminal: `eng_sk control 'VPN CHECK OFF'`.
- `/eng_sk_vpn status` — Show the VPN confirmation setting. Terminal: `eng_sk /eng_sk_vpn status`.
- `VPN CHECK STATUS` — Show the VPN confirmation setting. Terminal: `eng_sk control 'VPN CHECK STATUS'`.
