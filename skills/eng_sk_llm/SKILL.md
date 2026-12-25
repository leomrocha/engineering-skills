---
name: eng_sk_llm
description: "Terminal: 0 model requests. Set model permission, stop requests, or restrict location."
---

# eng_sk_llm

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_llm on` — Permit subsequent eligible optional model requests. Terminal: `eng_sk /eng_sk_llm on`.
- `ENGINEERING LLM ON` — Permit subsequent eligible optional model requests. Terminal: `eng_sk control 'ENGINEERING LLM ON'`.
- `/eng_sk_llm off` — Block new optional model requests. Terminal: `eng_sk /eng_sk_llm off`.
- `ENGINEERING LLM OFF` — Block new optional model requests. Terminal: `eng_sk control 'ENGINEERING LLM OFF'`.
- `/eng_sk_llm status` — Show the model permission and outstanding work. Terminal: `eng_sk /eng_sk_llm status`.
- `ENGINEERING LLM STATUS` — Show the model permission and outstanding work. Terminal: `eng_sk control 'ENGINEERING LLM STATUS'`.
- `/eng_sk_llm local` — Restrict eligible models to the local location. Terminal: `eng_sk /eng_sk_llm local`.
- `ENGINEERING LLM LOCAL ONLY` — Restrict eligible models to the local location. Terminal: `eng_sk control 'ENGINEERING LLM LOCAL ONLY'`.
- `/eng_sk_llm host` — Restrict eligible models to the host location. Terminal: `eng_sk /eng_sk_llm host`.
- `ENGINEERING LLM HOST ONLY` — Restrict eligible models to the host location. Terminal: `eng_sk control 'ENGINEERING LLM HOST ONLY'`.
- `/eng_sk_llm any` — Remove the location preference. A project policy that restricts the locations still applies. Terminal: `eng_sk /eng_sk_llm any`.
- `ENGINEERING LLM ANY` — Remove the location preference. A project policy that restricts the locations still applies. Terminal: `eng_sk control 'ENGINEERING LLM ANY'`.
- `/eng_sk_llm stop` — Request cancellation of sent attempts and hold queued attempts. The model permission stays. Terminal: `eng_sk /eng_sk_llm stop`.
- `ENGINEERING LLM STOP` — Request cancellation of sent attempts and hold queued attempts. The model permission stays. Terminal: `eng_sk control 'ENGINEERING LLM STOP'`.
