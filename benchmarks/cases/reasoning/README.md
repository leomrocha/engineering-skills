# Cases of the suite reasoning

The project authors wrote the facts, the rules and the expected answers in `cases.json` by hand. The suite also compares each result with a small evaluator in `harness/benchmark/suites/reasoning.py`, which shares no code with the product. The random programs have the split held-out.

| List | Content |
|---|---|
| `programs` | exceptions, dates, rule versions, numeric conditions, graphs, conflicts and recursion |
| `consultations` | conclusions, absent premises and assumptions from observations |
| `claims` | incompatible values, units, conditions, editions and one wrong source |
| `decisions` | open, contested and unaffected decisions |

The evaluator covers transitive and inverse properties, class trees, patterns, exceptions, numeric conditions, dates and strata. It covers no other OWL rule.
