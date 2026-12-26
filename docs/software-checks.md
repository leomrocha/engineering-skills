---
layout: default
title: Verify software callers against test executions
---

# Verify software callers against test executions

The [software checker](../harness/software_checks.py) follows a change from the software requirement through direct and indirect callers to test outcomes. It counts an execution only when the ticket, caller, expected output and current scope agree. The check covers software behavior. A separate discipline review owns the physical decision.

## Record the change and its callers

Follow the [change impact procedure](../skills/engineering-discussion/references/change-impact.md) and [software engineering guidance](../skills/software-engineering/SKILL.md). Give the item an `id`, a `subject`, its `requirement` and the discipline `software`. Supply the method, procedure ID, procedure revision and conditions when they govern the check. Create a `software` object with the following fields.

| Field | Evidence |
|---|---|
| `revision` | Name the exact software revision. |
| `changed` | List the changed components. |
| `dependencies` | Map each component to the components it calls. Include leaves with empty lists. |
| `inventory` | Give the source locator in `evidence`, the inventory `revision` and the Boolean `complete`. Preserve the continuation `next` and `remaining` count when a search stops. |
| `tickets` | Give every changed component and affected caller a check. Each ticket names its `id`, `caller`, `test`, `phase` and `expected` observation. |
| `executions` | Keep each receipt with its original execution ID and evidence locator. |

The checker reuses [route impact traversal](../harness/planning.py) to follow dependencies in reverse. An incomplete list can identify affected callers but cannot prove full coverage. The checker uses the supplied inventory. It cannot discover omitted edges without further source evidence.

The change review covers `implementation`, `installation`, `packaging`, `regression` and `recovery`. Select a test that actually exercises each named caller. Use concrete expected JSON values. For numerical tolerances the test function must evaluate the applicable numerical criterion separately and return the evidence that the ticket expects.

## Connect the test runner

Only the authorized test runner supplies a trusted local function to `observe`. The function takes no arguments and returns a JSON observation. Its name must match the ticket. Wrap the normal execution once. Never run a test merely to reread its result.

```python
from harness.software_checks import check, observe

receipt = observe(item, "client", "run-client", "tests/test_software_checks.py:20", client)
item["software"]["executions"].append(receipt)
review = check(item)
```

The [executable fixture](../tests/test_software_checks.py) uses a calculation, a direct service caller and an indirect client. It builds a ZIP file, extracts the output into a temporary directory and recovers a damaged file. The fixture expects six passing tickets and excludes the independent component. The receipt digest detects changed content. The caller must establish trust in the runner and evidence source independently.

## Read results and recover

Missing tickets, skipped checks and stale executions leave coverage open. A different observation or execution error fails its ticket. Contradictory executions produce a conflict. The checker keeps independent results and names missing evidence in `gaps`. It lists skipped or stale runs under `excluded`. The `coverage` counters distinguish affected components, tickets, evaluated tickets and passing tickets.

When the requirement, caller graph, method or code changes, review the affected obligations before reusing a result. Supply the missing inventory page or execution evidence. Call `check(item)` again to read the updated evidence without running code or changing state. Keep earlier results for comparison. An automated check grants no authorization or owner acceptance.
