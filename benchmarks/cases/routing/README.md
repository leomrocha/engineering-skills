# Cases of the suite routing

The project authors wrote each case. The files `development.json` and `held-out.json` hold the two splits.

| Variant | What runs |
|---|---|
| `phrase-match` | Baseline: a fixed script searches stop words and role names. It uses no model and no person. |
| `hook-rules` | `eng_sk hook` with the classifier off |
| `hook-parser` | `eng_sk hook` with the optional local spaCy classifier. The attempt starts the classifier process and stops it. |
| `route-full`, `route-compact` | `eng_sk route ROLE --mode MODE --detail full` or `compact` |

The suite reports sizes in bytes. It holds no token value, because no attempt calls a model.

Not measured: top-k coverage, because a route names one choice; wrong tool calls and contrary actions of a model, because no model runs; scoped preferences and cancellation of a running task.
