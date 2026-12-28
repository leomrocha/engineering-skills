---
name: eng-sk-classifier
description: "Terminal: 0 model requests. Turn the local request classifier on or off, or show status."
---

# eng_sk_classifier

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

The classifier defaults on when the user's `local-models.json` is absent. `off` creates an explicit user setting that overrides this default.

- `/eng_sk_classifier on` — Turn the classifier on and load it in the resident local process. spaCy comes from the shared uv environment. With the file uv.lock of the package, uv installs an absent library. Without this file, the command names the library and changes no setting. Terminal: `eng_sk /eng_sk_classifier on`.
- `ENGINEERING CLASSIFIER ON` — Turn the classifier on and load it in the resident local process. spaCy comes from the shared uv environment. With the file uv.lock of the package, uv installs an absent library. Without this file, the command names the library and changes no setting. Terminal: `eng_sk control 'ENGINEERING CLASSIFIER ON'`.
- `/eng_sk_classifier off` — Turn the classifier off. The word rules stay active. Terminal: `eng_sk /eng_sk_classifier off`.
- `ENGINEERING CLASSIFIER OFF` — Turn the classifier off. The word rules stay active. Terminal: `eng_sk control 'ENGINEERING CLASSIFIER OFF'`.
- `/eng_sk_classifier status` — Show the setting, the installed library and the resident local process. Terminal: `eng_sk /eng_sk_classifier status`.
- `ENGINEERING CLASSIFIER STATUS` — Show the setting, the installed library and the resident local process. Terminal: `eng_sk control 'ENGINEERING CLASSIFIER STATUS'`.
