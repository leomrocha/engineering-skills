---
layout: default
title: Check physical quantities against governing limits
---

# Check a physical quantity against its governing limits

The [decision reviewer](../harness/engineering_review.py) calls [the scalar checker](../harness/discipline_checks.py) for a physical item. Keep software execution, numerical comparison, physical validation and owner acceptance separate. Use one decision item per discipline, quantity and set of operating conditions. A software test cannot supply a clearance or voltage limit.

## Mechanical fixture

The following fictional item exercises the numerical check only. The gauge reading and the drawing supply different evidence. The test makes no claim about a real assembly.

```json
{
  "id": "fit", "discipline": "mechanical", "subject": "Bearing clearance",
  "requirement": "Meet the minimum clearance",
  "physical": {
    "procedure": {
      "id": "fit-inspection", "revision": "A", "discipline": "mechanical",
      "source": "Fixture drawing A, detail 3", "quantity": "clearance",
      "unit": "mm", "conditions": {"state": "assembled"}, "method": "gauge",
      "limits": [{"side": "min", "value": 0.1, "inclusive": true,
                  "source": "Fixture drawing A, detail 3"}]
    },
    "observation": {
      "revision": "A", "quantity": "clearance", "unit": "mm",
      "conditions": {"state": "assembled"}, "method": "gauge",
      "source": "Fixture gauge reading 1", "kind": "measured",
      "value": 0.2, "uncertainty": 0.01
    }
  }
}
```

The observation covers 0.19 to 0.21 mm. The interval meets the inclusive minimum of 0.1 mm. The checker returns `PASS` for the supplied numbers. It leaves physical validation and owner acceptance at `UNDETERMINED`.

## Method and evidence checks

The reviewer supplies the procedure from the applicable project record. The checker reads the input only. It never selects a standard, converts a unit, executes a method or writes a decision. A proposed rule cannot supply a governing limit. Specify `state` as `SPECIFIED` for a governing rule or omit that field for an existing governing procedure.

| Input | Check |
|---|---|
| `procedure_id`, `procedure_revision`, `method`, `conditions` on the item | Each supplied field must match the procedure. The observation names its method and the procedure revision. |
| `quantity`, `unit`, `conditions` | Match the observation to the procedure exactly, including unit case. State operating conditions explicitly. |
| `datum`, `schedule`, `exception` | Repeat each applicable condition on the procedure and observation. An exception requires a procedure `exception_source`. |
| `kind` | Use `measured`, `source-reported`, `calculated` or `simulated`. For calculations and simulations provide the observation’s `calculation` locator. The scalar check does not replay the calculation. |
| `limits` | Each `min` or `max` needs a source, value and Boolean `inclusive`. The [Wave 5 comparison](../kb/goal_comparison.py) handles symmetric uncertainty with nonnegative numeric limits. The [feature checker](../skills/feature-tolerances/scripts/assess.py) also handles signed limits, decimal strings and asymmetric intervals. |
| `uncertainty` | Supply one nonnegative magnitude or a pair of `lower` and `upper` magnitudes in the observation unit. Only explicit zero expresses zero uncertainty. |
| `date`, `valid_from`, `valid_until` | The item supplies the question date. Each source supplies its validity dates when available. `valid_until` names the first day outside validity. The checker never substitutes the current date. |

For a cable voltage-drop check, supply the electrical procedure, operating current, voltage unit and maximum from that project. The [test fixtures](../tests/test_discipline_checks.py) also cover a thermal minimum, conflicting requirements, missing evidence and mixed validity dates.

The checker preserves every limit verdict. It returns `INCONCLUSIVE` for an interval crossing a limit, `FAIL` for an interval wholly outside a limit and `CONFLICT` for incompatible limits or explicit opposing evidence in `physical.conflicts`. Missing uncertainty leaves the interval verdict at `UNKNOWN` and preserves the point comparison. A missing method or incompatible condition blocks only the affected comparison. Recover the named evidence and repeat that item. [Result, information and validity flags](../harness/flags.py) describe independent aspects of the decision.
