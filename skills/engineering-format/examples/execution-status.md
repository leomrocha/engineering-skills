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

### Running

| Wave | Name | What it is | Tasks executed here | Plan | Model | Status |
|---|---|---|---|---|---|---|

### Ready

| Wave | Name | What it is | Tasks executed here | Plan | Model | Status |
|---|---|---|---|---|---|---|
| 1.2 | Fixture report | Report that gives the result of the comparison | - | COMPLETE, comparison prerequisite DONE, planned model Fixture model | - | READY |

### Waiting

| Wave | Name | What it is | Tasks executed here | Plan | Model | Status |
|---|---|---|---|---|---|---|

### Backlog

| Wave | Name | What it is | Tasks executed here | Plan | Model | Status |
|---|---|---|---|---|---|---|
| 2.1 | Second fixture comparison | The same comparison with a second fixture | - | INCOMPLETE, fixture dimensions missing | - | BACKLOG |

### Done

| Wave | Name | What it is | Tasks executed here | Plan | Model | Status |
|---|---|---|---|---|---|---|
| 1.1 | Fixture comparison | Comparison of the fixture dimensions with the recorded result | Receipt `fixture-measure-1`, comparison stage `VERIFIED`, `result_digest` check `VERIFIED` | COMPLETE | UNAVAILABLE | DONE |
