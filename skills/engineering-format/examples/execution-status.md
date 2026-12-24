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

| Vague | Nom | Tâches exécutées ici | Modèle | Statut |
|---|---|---|---|---|
| 1 | fixture dimensional comparison | Receipt `fixture-measure-1`; stage `comparison`: `VERIFIED`; check `result_digest`: `VERIFIED`. | UNAVAILABLE | VERIFIED |
