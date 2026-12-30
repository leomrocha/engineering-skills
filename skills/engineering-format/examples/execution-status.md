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

| Wave | Name | What it is | Tasks executed here | Plan | Model | Status |
|---|---|---|---|---|---|---|
| 1.1 | Fixture comparison | Comparison of the fixture dimensions with the recorded result | Receipt `fixture-measure-1`; stage `comparison`: `VERIFIED`; check `result_digest`: `VERIFIED` | COMPLETE | UNAVAILABLE | DONE |
| 1.2 | Fixture report | Report that gives the result of the comparison | - | COMPLETE | Fixture model, planned | WAITING for the assignment "Fixture comparison" |
| 2.1 | Second fixture comparison | The same comparison with a second fixture | - | INCOMPLETE: no fixture dimensions | - | BACKLOG |
