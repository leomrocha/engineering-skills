# Decision

## Synthetic typed report input

This fixture demonstrates the `decision` view. The fixture records no project decision.

```json
{
  "request_id": "decision-fixture-1",
  "original_request": "Compare the two fixture layouts.",
  "view": "decision",
  "sections": [{
    "kind": "decision",
    "data": {
      "option_id": "layout-A",
      "alternatives": [
        {
          "id": "layout-A",
          "description": "Use fixture layout A.",
          "supporting_evidence": [{"kind": "fixture", "id": "layout-check", "revision": "R1", "locator": "fixture:case-1"}]
        },
        {
          "id": "layout-B",
          "description": "Use fixture layout B.",
          "competing_evidence": [{"kind": "fixture", "id": "clearance-check", "revision": "R1", "locator": "fixture:case-2"}]
        }
      ],
      "scope": "synthetic fixture layout comparison",
      "owner": "fixture owner",
      "owner_decision": "Select layout A for this synthetic case.",
      "next_intervention": "Check the selected result digest against the fixture receipt.",
      "model_interpretation": "The fixture record supports layout A under the recorded scope."
    }
  }]
}
```

## Renderer output

Option id — layout-A

Alternatives —
- layout-A — Use fixture layout A.
  Supporting evidence — layout-check (R1), fixture:case-1
- layout-B — Use fixture layout B.
  Competing evidence — clearance-check (R1), fixture:case-2

Owner — fixture owner

Owner decision — Select layout A for this synthetic case.

Next intervention — Check the selected result digest against the fixture receipt.

Model interpretation — The fixture record supports layout A under the recorded scope.

Scope — synthetic fixture layout comparison
