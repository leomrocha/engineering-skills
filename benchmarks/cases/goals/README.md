# Cases of the suite goals

| Variant | What runs |
|---|---|
| `script` | Baseline: a fixed script runs the procedure with Python and writes the output file |
| `eng-sk-serial` | `eng_sk prepare` through `eng_sk execute`, one step at a time |
| `eng-sk-parallel` | The same steps with 4 workers, for cases with independent steps |

The disposable project holds one invented knowledge base with one record, because a procedure needs a present knowledge source. The case therefore needs no database of the installation. The times hold the check of this small file and state nothing about a large knowledge base.

The case `interrupted-run` stops the process that the attempt started, then runs `eng_sk recover` and `eng_sk resume`.

Not measured: goal records with continuation to the goal, because the launcher asks for a terminal confirmation; reservations; shared observations; a failed rollback.
