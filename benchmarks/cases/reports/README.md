# Cases of the suite reports

| Variant | What runs |
|---|---|
| `ordinary` | Baseline: a fixed script writes one line for each question with the first claim of its evidence |
| `eng-sk-report` | `eng_sk report` with the same questions and evidence records |

The scorer searches the Markdown for values, disagreement statements and open questions. Each attempt saves its report as `blind-NNNNNNNN.md` in the evidence folder of the run.

Human quality is unmeasured. [rubric.md](rubric.md) holds the rubric and the form.
