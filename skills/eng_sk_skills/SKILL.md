---
name: eng_sk_skills
description: "Terminal: 0 model requests. List and inspect skills, or change skill preferences."
---

# eng_sk_skills

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_skills list` — Show registered skill IDs and permissions. Terminal: `eng_sk /eng_sk_skills list`.
- `ENGINEERING SKILLS LIST` — Show registered skill IDs and permissions. Terminal: `eng_sk control 'ENGINEERING SKILLS LIST'`.
- `/eng_sk_skills status engineering-router` — Show the selected skill's scope and permission. Terminal: `eng_sk /eng_sk_skills status engineering-router`.
- `ENGINEERING SKILLS STATUS engineering-router` — Show the selected skill's scope and permission. Terminal: `eng_sk control 'ENGINEERING SKILLS STATUS engineering-router'`.
- `/eng_sk_skills enable engineering-router` — Allow the selected skill in the project harness. Terminal: `eng_sk /eng_sk_skills enable engineering-router`.
- `ENGINEERING SKILLS ENABLE engineering-router` — Allow the selected skill in the project harness. Terminal: `eng_sk control 'ENGINEERING SKILLS ENABLE engineering-router'`.
- `/eng_sk_skills disable engineering-router` — Block harness operations that require the selected skill. Terminal: `eng_sk /eng_sk_skills disable engineering-router`.
- `ENGINEERING SKILLS DISABLE engineering-router` — Block harness operations that require the selected skill. Terminal: `eng_sk control 'ENGINEERING SKILLS DISABLE engineering-router'`.
- `/eng_sk_skills enable engineering-router --host` — Preview enabling the selected skill in the host. Apply through the terminal menu. Terminal: `eng_sk /eng_sk_skills enable engineering-router --host`.
- `ENGINEERING SKILLS ENABLE engineering-router --host` — Preview enabling the selected skill in the host. Apply through the terminal menu. Terminal: `eng_sk control 'ENGINEERING SKILLS ENABLE engineering-router --host'`.
- `/eng_sk_skills disable engineering-router --host` — Preview disabling the selected skill in the host. Apply through the terminal menu. Terminal: `eng_sk /eng_sk_skills disable engineering-router --host`.
- `ENGINEERING SKILLS DISABLE engineering-router --host` — Preview disabling the selected skill in the host. Apply through the terminal menu. Terminal: `eng_sk control 'ENGINEERING SKILLS DISABLE engineering-router --host'`.
