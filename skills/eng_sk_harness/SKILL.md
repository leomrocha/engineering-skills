---
name: eng_sk_harness
description: "Terminal: 0 model requests. Turn the harness on or off, or show status."
---

# eng_sk_harness

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_harness on` — Enable harness routing and authorized operations. Terminal: `eng_sk /eng_sk_harness on`.
- `ENGINEERING HARNESS ON` — Enable harness routing and authorized operations. Terminal: `eng_sk control 'ENGINEERING HARNESS ON'`.
- `/eng_sk_harness off` — Pause harness routing and new effects. Terminal: `eng_sk /eng_sk_harness off`.
- `ENGINEERING HARNESS OFF` — Pause harness routing and new effects. Terminal: `eng_sk control 'ENGINEERING HARNESS OFF'`.
- `/eng_sk_harness status` — Show the harness setting and outstanding work. Terminal: `eng_sk /eng_sk_harness status`.
- `ENGINEERING HARNESS STATUS` — Show the harness setting and outstanding work. Terminal: `eng_sk control 'ENGINEERING HARNESS STATUS'`.
