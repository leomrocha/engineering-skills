# Existing measures and their place in the benchmark

This inventory lists each measure that existed before `eng_sk benchmark`. The states are: `called` (an adapter runs the original code), `reused` (the benchmark uses its records or method), `separate` (the measure runs with its own command, and the reason stands here).

The suite `existing-tools` ([existing.py](../harness/benchmark/suites/existing.py)) holds the adapters. Each adapter keeps the definitions, the expected values and the counters of the original code.

| Measure | State | Place or reason |
|---|---|---|
| `benchmarks/phase1_replay.py`, 28 cases in `tests/fixtures/phase1-replay.json` | called | Case `phase1-replay`, kind `replay`. The fixture contains 10 routing cases, 6 controls, 11 project-independent synthetic report and recall cases, and 1 case awaiting an owner-supplied manifest. The metric `existing.unknown_cases` counts cases without available inputs. |
| `benchmarks/reasoning_cases.py`, 74 cases | called | Case `reasoning-cases`. One failure record for each case that fails. |
| `benchmarks/kb_search_production.py`: scan, index, recall, precision, query time, index size and build | called | Case `production-search-N`, variants `scan` and `index`. The quality counters use the first 10 records of a page, as in the original code. |
| `benchmarks/kb_search_production.py`: freshness after a change, pages | called | Case `search-freshness-N` |
| `benchmarks/kb_search_production.py` on a packaged database | separate | The original command takes `--existing`. The database is not a file of the package. |
| `benchmarks/kb_search.py`: scan against FTS5 on a table that is not the product schema | separate | The production comparison covers the question with the product schema and the product search function. The command stays usable. |
| `kb/benchmark.py`, M1, M3, M4, M5, M10 | called | Case `kb-measures-fixture` on a new database with known defects. The profile `full` adds M1, M3, M4 and M10 on `kb/ontology-engineering/ontology.sqlite3`. |
| `kb/benchmark.py`, M2 | separate | The measure needs the passage map of an extracted document. The original command builds it from `--targets`. The observation is `unavailable` with this reason. |
| `kb/benchmark.py`, M6, M7, M8, M9, M11 | separate | A model answers, checks or builds. The offline benchmark starts no model. The original command uses `ENG_SK_BENCHMARK_DEPLOYMENT`. Each observation is `unavailable` with its reason. |
| `kb/benchmark.py compare` | reused | `eng_sk benchmark --compare` has the same rule: a measure without a value on one side gives no result. |
| `harness/workflow_usage.py` with `harness/incidents.py` and dispatch records | called | Case `workflow-usage` checks attempts, retries, recoveries, time, signals and token coverage on a known sequence. |
| `benchmarks/controlled-language/`: 27 cases with a rubric | separate | The rubric scores answers of a model or a writer. The offline benchmark starts no model and has no reviewer. |
| `benchmarks/opensees_axial.py`, `benchmarks/lammps_pair.py` | separate | The solvers are not part of the project environment. `opensees-result.json` and `lammps-result.json` hold saved results. |
| `tests/bench_graph_exploration.py`, `tests/bench_graph_ui_controls.py`, `tests/bench_media_ui_browser.py`, `tests/bench_search_ui_browser.py` | separate | They need Chromium. The project environment does not declare it. |
| `kb/run_depth_cases.py` | separate | It replays the cases of an installed common folder. |
| `kb/improve.py`, tests and measures of an improvement iteration | separate | It needs an iteration file and a run configuration. It can change a knowledge base. |
| `kb/request_model.py`: spaCy classifier of the question type and the discipline | called | Suite `routing`, variant `hook-parser` against `hook-rules`. An absent library gives the state `unsupported`. |
| `kb/embedding.py`, `kb/vector_index.py`: local vectors | called | Suite `search`, variants `vector` and `joined`, in the profile `full` only. An absent model gives the state `unsupported`. |
| `kb/page_columns.py`, `kb/ocr.py`: extraction of page text | called | Suite `evidence`, variants `pipeline` and `ocr` |
| `kb/detect_languages.py`: language detection | separate | Its tests check behavior on fixtures. It has no saved measure. |

## Results that need attention

- `phase1-replay`: A run's `failures.md` names the absent facts for each case that does not meet its expectation. The synthetic cases cover their declared inputs; the pending case requires an owner-supplied manifest.
- M5 gives 0 for a database that it compares with its own export, when the identifiers have the form `urn:engineering-skills:kb:...`. The function `_namespace` of `kb/benchmark.py` adds `/` to an identifier without `/` and `#`, so the scope filter removes every term. The case `kb-measures-fixture` reports this failure.
