---
name: eng_sk_vectors
description: "Terminal: 0 model requests. Turn vector search on or off, select model or size, or show status."
---

# eng_sk_vectors

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

- `/eng_sk_vectors on` — Download the selected local model when it is absent, verify its digest and turn vector search on. The libraries come from the shared uv environment. With the file uv.lock of the package, uv installs an absent library. Without this file, the command names the library and changes no setting. Terminal: `eng_sk /eng_sk_vectors on`.
- `ENGINEERING VECTORS ON` — Download the selected local model when it is absent, verify its digest and turn vector search on. The libraries come from the shared uv environment. With the file uv.lock of the package, uv installs an absent library. Without this file, the command names the library and changes no setting. Terminal: `eng_sk control 'ENGINEERING VECTORS ON'`.
- `/eng_sk_vectors off` — Turn vector search off. The word search stays active. Terminal: `eng_sk /eng_sk_vectors off`.
- `ENGINEERING VECTORS OFF` — Turn vector search off. The word search stays active. Terminal: `eng_sk control 'ENGINEERING VECTORS OFF'`.
- `/eng_sk_vectors status` — Show the settings, the known models and the resident local process. Terminal: `eng_sk /eng_sk_vectors status`.
- `ENGINEERING VECTORS STATUS` — Show the settings, the known models and the resident local process. Terminal: `eng_sk control 'ENGINEERING VECTORS STATUS'`.
- `/eng_sk_vectors model multilingual-small` — Select a model of kb/vector-models.json and set its default sizes. Terminal: `eng_sk /eng_sk_vectors model multilingual-small`.
- `ENGINEERING VECTORS MODEL multilingual-small` — Select a model of kb/vector-models.json and set its default sizes. Terminal: `eng_sk control 'ENGINEERING VECTORS MODEL multilingual-small'`.
- `/eng_sk_vectors size 256` — Select the vector size of the first search step. Terminal: `eng_sk /eng_sk_vectors size 256`.
- `ENGINEERING VECTORS SIZE 256` — Select the vector size of the first search step. Terminal: `eng_sk control 'ENGINEERING VECTORS SIZE 256'`.
- `/eng_sk_vectors full size 384` — Select the larger vector size of the second search step; 0 removes that step. Terminal: `eng_sk /eng_sk_vectors full size 384`.
- `ENGINEERING VECTORS FULL SIZE 384` — Select the larger vector size of the second search step; 0 removes that step. Terminal: `eng_sk control 'ENGINEERING VECTORS FULL SIZE 384'`.
