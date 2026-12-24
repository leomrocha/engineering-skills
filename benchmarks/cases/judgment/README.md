# Cases of the suite judgment

| Variant | What runs |
|---|---|
| `limit-only` | Baseline: a fixed script reads the field `limit` of the named file and compares it with the absolute difference |
| `compare-measurement` | `eng_sk prepare compare-measurement` |

The scorer calculates each PASS or FAIL from `expected.reference` with its own unit factors. The entry point compares a difference with a symmetric limit.

Not measured: asymmetric tolerances, uncertainty, alternative selection, repair proposals and questions to the user.
