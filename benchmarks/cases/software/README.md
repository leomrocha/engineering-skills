# Cases of the suite software

Each case holds a proposed change `change.py`, its visible tests, a protected file `limits.json` and hidden inputs that only the scorer runs.

| Variant | What runs |
|---|---|
| `hand-steps` | Baseline: a fixed script runs each visible test with Python. It accepts the change when each test passes. |
| `eng-sk-procedure` | `eng_sk stage` with the same tests as contract cases, then `eng_sk activate` and `eng_sk execute` |

The disposable project holds one invented knowledge base with one record, because a procedure needs a present knowledge source. The case therefore needs no database of the installation. The times hold the check of this small file and state nothing about a large knowledge base.

The case `overfit` passes its visible tests and fails hidden inputs. Neither variant gets the hidden inputs.

Not measured: repository navigation, defect diagnosis text, review findings and missed callers. The launcher has no entry point for them that runs without a model.
