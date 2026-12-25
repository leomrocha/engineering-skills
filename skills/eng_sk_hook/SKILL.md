---
name: eng_sk_hook
description: "Terminal: 0 model requests. Inspect hook settings or preview hook attachment."
---

# eng_sk_hook

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_hook status` — Show hook permissions and project registration. Terminal: `eng_sk /eng_sk_hook status`.
- `ENGINEERING HOOK STATUS` — Show hook permissions and project registration. Terminal: `eng_sk control 'ENGINEERING HOOK STATUS'`.
- `/eng_sk_hook on` — Enable prompt routing. Terminal: `eng_sk /eng_sk_hook on`.
- `ENGINEERING HOOK ON` — Enable prompt routing. Terminal: `eng_sk control 'ENGINEERING HOOK ON'`.
- `/eng_sk_hook off` — Keep exact controls available and stop automatic prompt routing. Terminal: `eng_sk /eng_sk_hook off`.
- `ENGINEERING HOOK OFF` — Keep exact controls available and stop automatic prompt routing. Terminal: `eng_sk control 'ENGINEERING HOOK OFF'`.
- `/eng_sk_hook attach` — Preview restoration of the owned project hook. Terminal: `eng_sk /eng_sk_hook attach`.
- `ENGINEERING HOOK ATTACH` — Preview restoration of the owned project hook. Terminal: `eng_sk control 'ENGINEERING HOOK ATTACH'`.
- `/eng_sk_hook detach` — Preview removal of the owned project hook. Terminal: `eng_sk /eng_sk_hook detach`.
- `ENGINEERING HOOK DETACH` — Preview removal of the owned project hook. Terminal: `eng_sk control 'ENGINEERING HOOK DETACH'`.
- `/eng_sk_hook session status` — Show session startup permission, registration, trust and digest. Terminal: `eng_sk /eng_sk_hook session status`.
- `/eng_sk_hook session on` — Enable router injection for the next eligible session event. Terminal: `eng_sk /eng_sk_hook session on`.
- `/eng_sk_hook session off` — Stop future router injection. Start a fresh session to discard existing context. Terminal: `eng_sk /eng_sk_hook session off`.
- `/eng_sk_hook session attach` — Preview restoring the owned project session hook. Terminal: `eng_sk /eng_sk_hook session attach`.
- `/eng_sk_hook session detach` — Preview removing the owned project session hook. Terminal: `eng_sk /eng_sk_hook session detach`.
