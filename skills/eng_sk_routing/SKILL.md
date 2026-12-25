---
name: eng_sk_routing
description: "Terminal: 0 model requests. Show model route eligibility and exclusions."
---

# eng_sk_routing

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_routing` — Read model route eligibility and reasons for exclusion. Terminal: `eng_sk /eng_sk_routing`.
- `LLM ROUTING` — Read model route eligibility and reasons for exclusion. Terminal: `eng_sk control 'LLM ROUTING'`.
