---
name: eng_sk_help
description: "Terminal: 0 model requests. Show command families and terminal examples."
---

# eng_sk_help

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

Use `eng_sk /eng_sk_help dreamon` to show project DreamOn controls and their legacy area equivalents.

- `/eng_sk_help` — Read command examples and their effects. Terminal: `eng_sk /eng_sk_help`.
- `ENGINEERING HELP` — Read command examples and their effects. Terminal: `eng_sk control 'ENGINEERING HELP'`.
- `/eng_sk_help harness` — Read command examples and their effects. Terminal: `eng_sk /eng_sk_help harness`.
- `ENGINEERING HELP harness` — Read command examples and their effects. Terminal: `eng_sk control 'ENGINEERING HELP harness'`.
