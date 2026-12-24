# Cases of the suite reuse

| Variant | What runs |
|---|---|
| `fresh` | Baseline and forced fresh reference: the calculation runs again at each step |
| `eng-sk-reuse` | `eng_sk execute` with a declared read-only calculation |

The execution count of `eng-sk-reuse` comes from the field `invocation_count` of the receipt of the product. The scorer checks each value independently.

The metrics `time.operation` with the operations `first-use` and `repeated-use` record the first request and each later request.

Not measured: reuse of past cases, source knowledge and owner decisions, and reuse across sessions.
