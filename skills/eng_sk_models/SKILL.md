---
name: eng_sk_models
description: "Terminal: 0 model requests. List, add, enable, or disable model deployments."
---

# eng_sk_models

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_models` — Show the registered models. Terminal: `eng_sk /eng_sk_models`.
- `LLM MODELS` — Show the registered models. Terminal: `eng_sk control 'LLM MODELS'`.
- `/eng_sk_models list` — Show the registered models. Terminal: `eng_sk /eng_sk_models list`.
- `/eng_sk_models add` — Show the deployment registration form. Use the terminal record input to register a deployment. Terminal: `eng_sk /eng_sk_models add`.
- `LLM ADD MODEL` — Show the deployment registration form. Use the terminal record input to register a deployment. Terminal: `eng_sk control 'LLM ADD MODEL'`.
- `/eng_sk_models enable Example.ID` — Enable the selected deployment. A model call with an unknown result disables its deployment; the attempt record names the deployment and this command. Terminal: `eng_sk /eng_sk_models enable Example.ID`.
- `LLM ENABLE MODEL Example.ID` — Enable the selected deployment. A model call with an unknown result disables its deployment; the attempt record names the deployment and this command. Terminal: `eng_sk control 'LLM ENABLE MODEL Example.ID'`.
- `/eng_sk_models disable Example.ID` — Disable the selected deployment. Terminal: `eng_sk /eng_sk_models disable Example.ID`.
- `LLM DISABLE MODEL Example.ID` — Disable the selected deployment. Terminal: `eng_sk control 'LLM DISABLE MODEL Example.ID'`.
- `/eng_sk_models update Example.ID` — Show the deployment registration form. The terminal record input holds the changed fields only, and null removes a field. The changed deployment starts disabled. Terminal: `eng_sk /eng_sk_models update Example.ID`.
- `/eng_sk_models remove Example.ID` — Remove the selected deployment. Terminal: `eng_sk /eng_sk_models remove Example.ID`.
