---
name: eng_sk_services
description: "Terminal: 0 model requests. List, add, enable, or disable model services."
---

# eng_sk_services

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_services` — Show the registered services. Terminal: `eng_sk /eng_sk_services`.
- `LLM SERVICES` — Show the registered services. Terminal: `eng_sk control 'LLM SERVICES'`.
- `/eng_sk_services list` — Show the registered services. Terminal: `eng_sk /eng_sk_services list`.
- `/eng_sk_services add` — Show the service registration form. Use the terminal record input to register a service. Terminal: `eng_sk /eng_sk_services add`.
- `LLM ADD SERVICE` — Show the service registration form. Use the terminal record input to register a service. Terminal: `eng_sk control 'LLM ADD SERVICE'`.
- `/eng_sk_services enable Example.ID` — Enable the selected service. Terminal: `eng_sk /eng_sk_services enable Example.ID`.
- `LLM ENABLE SERVICE Example.ID` — Enable the selected service. Terminal: `eng_sk control 'LLM ENABLE SERVICE Example.ID'`.
- `/eng_sk_services disable Example.ID` — Disable the selected service. Terminal: `eng_sk /eng_sk_services disable Example.ID`.
- `LLM DISABLE SERVICE Example.ID` — Disable the selected service. Terminal: `eng_sk control 'LLM DISABLE SERVICE Example.ID'`.
- `/eng_sk_services update Example.ID` — Show the service registration form. The terminal record input holds the changed fields only, and null removes a field. The changed service starts disabled. Terminal: `eng_sk /eng_sk_services update Example.ID`.
- `/eng_sk_services remove Example.ID` — Remove the selected service. The reply names each model that depends on it. Terminal: `eng_sk /eng_sk_services remove Example.ID`.
