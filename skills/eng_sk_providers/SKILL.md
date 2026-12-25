---
name: eng_sk_providers
description: "Terminal: 0 model requests. List, add, enable, or disable model providers."
---

# eng_sk_providers

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_providers` — Show the registered providers. Terminal: `eng_sk /eng_sk_providers`.
- `LLM PROVIDERS` — Show the registered providers. Terminal: `eng_sk control 'LLM PROVIDERS'`.
- `/eng_sk_providers list` — Show the registered providers. Terminal: `eng_sk /eng_sk_providers list`.
- `/eng_sk_providers add` — Show the provider registration form. Use the terminal record input to register a provider. Terminal: `eng_sk /eng_sk_providers add`.
- `LLM ADD PROVIDER` — Show the provider registration form. Use the terminal record input to register a provider. Terminal: `eng_sk control 'LLM ADD PROVIDER'`.
- `/eng_sk_providers enable Example.ID` — Enable the selected provider. Terminal: `eng_sk /eng_sk_providers enable Example.ID`.
- `LLM ENABLE PROVIDER Example.ID` — Enable the selected provider. Terminal: `eng_sk control 'LLM ENABLE PROVIDER Example.ID'`.
- `/eng_sk_providers disable Example.ID` — Disable the selected provider. Terminal: `eng_sk /eng_sk_providers disable Example.ID`.
- `LLM DISABLE PROVIDER Example.ID` — Disable the selected provider. Terminal: `eng_sk control 'LLM DISABLE PROVIDER Example.ID'`.
- `/eng_sk_providers update Example.ID` — Show the provider registration form. The terminal record input holds the changed fields only, and null removes a field. The changed provider starts disabled. Terminal: `eng_sk /eng_sk_providers update Example.ID`.
- `/eng_sk_providers remove Example.ID` — Remove the selected provider. The reply names each service that depends on it. Terminal: `eng_sk /eng_sk_providers remove Example.ID`.
