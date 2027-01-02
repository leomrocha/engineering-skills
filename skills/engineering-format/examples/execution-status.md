# Execution Status

## Synthetic typed report input

This fixture demonstrates the `progress` view. The fixture records no project execution.

```json
{
  "request_id": "progress-fixture-1",
  "original_request": "Report the fixture stage status.",
  "view": "progress",
  "sections": [{
    "kind": "progress",
    "data": {
      "receipt_id": "fixture-measure-1",
      "stage": "comparison",
      "stage_state": "VERIFIED",
      "check_state": "VERIFIED",
      "approval_state": "NOT_APPLICABLE",
      "next_intervention": "Read the recorded result for the decision.",
      "scope": "synthetic fixture comparison"
    }
  }]
}
```

## Renderer output

Receipt id — fixture-measure-1

Stage — comparison

Stage state — VERIFIED

Check state — VERIFIED

Approval state — NOT_APPLICABLE

Next intervention — Read the recorded result for the decision.

Scope — synthetic fixture comparison

## Execution-status handoff

| Task ID | Name | What it is | Work done | Work todo | Problems | Model | Status |
|---|---|---|---|---|---|---|---|
| 1.1 | Fixture comparison | Comparison of fixture dimensions with the recorded result | Compared dimensions | - | - | UNKNOWN | DONE |
| 1.2 | Fixture report | Report of the comparison result | - | Fixture model will write report | - | - | READY |
| 2.1 | Second fixture comparison | Comparison with a second fixture | - | Obtain fixture dimensions and compare | Fixture dimensions are missing | - | BACKLOG |

## Checked execution status

This synthetic report uses a fixture plan as its independent inventory. The writer has a receipt for task `B` and knows the name and scope of task `C` from the plan.

```json
{
  "period": "current session",
  "scope": "fixture project session",
  "inventory_source": {"locator": "fixture-plan.md", "revision": "R1"},
  "inventory": [
    {"task_id": "B", "component": "Verify candidate", "what": "Verification of the candidate"},
    {"task_id": "C", "component": "Record findings", "what": "Recording of all review findings"}
  ],
  "rows": [{
    "task_id": "B",
    "action": "Built the candidate and checked its manifest.",
    "todo": "Verify the installed version.",
    "state": "RUNNING",
    "model": "Fixture model",
    "evidence": {
      "task_id": "B",
      "period": "current session",
      "scope": "fixture project session",
      "inventory_revision": "R1",
      "locator": "fixture receipt B"
    }
  }]
}
```

The renderer includes both tasks and reports the missing receipt for task `C` in its row. Standard error names the missing draft task ID and receipt.

| Task ID | Name | What it is | Work done | Work todo | Problems | Model | Status |
|---|---|---|---|---|---|---|---|
| B | Verify candidate | Verification of the candidate | Built the candidate and checked its manifest. | Verify the installed version. | - | Fixture model | RUNNING |
| C | Record findings | Recording of all review findings | - | - | Missing execution receipt for this task. | - | UNKNOWN |
