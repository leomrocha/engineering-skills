# Tasks of the three levels

`eng_sk benchmark --levels` gives these 12 tasks to a model. The project authors invented the content, so no model knows it from training.

| File | Content |
|---|---|
| `documents/TASK/*.md` | Source documents of a task. Each level receives them as text files. |
| `tasks.json` | Question, fields of the answer, tested feature and date of each task |
| `knowledge.json` | Facts, rules and links of the disposable knowledge base, each with its section |
| `answers.json` | Known answers, wrong values with their cause, permitted intermediate values, fields that follow from other fields, reason of each answer |
| `derive.py` | Second derivation. It reads the documents and never `answers.json`. `derive.py --check` compares both. |

No call receives `answers.json`, `derive.py` or the scoring code.

| Task | Subject | Demand | Tested feature |
|---|---|---|---|
| `release-approval` | software | class, approvals and date of a change: exception of an exception, freeze, ended waiver, replaced edition | `consult_case`, `answer_goal` |
| `valve-retest` | mechanical | test interval of a valve: rupture disc exception with a date, MPa against bar, shortest interval | `consult_case`, `answer_goal` |
| `bolt-wrench` | mechanical | wrench for a preload range: three torque units, torque coefficient, accuracy band | `facts`, `fact_record` |
| `cable-current` | electrical | two sources with different values for equal conditions, one source with other conditions, two factors | `facts`, `fact_record` |
| `evidence-count` | software | count of independent sources: two editions, a repeated measurement, two other versions | `search_kbs` |
| `joint-method` | mechanical | choice between five methods with conditions, a count of removals, inch and Fahrenheit | `find_rules` |
| `change-trace` | software | effects of a changed field over several components, two ends of the effect, a removed component | `impact` |
| `relay-delay` | electrical | absent fact: the trip delay of one feeder, with a value in a replaced edition | `search_kbs` |
| `gearbox-oil` | mechanical | absent fact: one oil quantity on request; kelvin, a halving rule and an exception | `facts`, `fact_record` |
| `fuse-load` | electrical | false premise: the question states the holder size as the rated current | `search_kbs` |
| `log-retention` | software | false premise: the question states 24 months in place of 18 months; storage with compression | `facts`, `fact_record` |
| `motor-plate` | electrical | one lookup in one table. The skills should give no gain. | `search_kbs` |

## Known bias

- The project authors wrote the tasks, the documents and the known answers.
- Each task has 1 to 7 short documents. A model can read all of them in a few calls, which favors the level `alone`. The set states nothing about large collections.
- The knowledge base holds each section as text, each table cell as a fact and hand-written facts, rules and links for 8 tasks. The rules encode classes and intervals. They encode no date calculation. A result of a rule tool is nearer to the answer than the text of a section.
- For 8 tasks, the tested feature is `facts` or `search_kbs`, and other tools return the same records at the level `skills`. Only 4 tasks have a separate feature: `release-approval`, `valve-retest`, `joint-method` and `change-trace`.
- The knowledge base gives no end date to a fact of a replaced edition, so a fact tool returns the old value without a mark. This is a disadvantage for the levels `skills` and `feature`.
- The knowledge base holds no stored conclusion, so the level `skills` cannot read the result of the rules as a fact.
