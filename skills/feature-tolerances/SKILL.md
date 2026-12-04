---
name: feature-tolerances
description: Record undefined, proposed and specified engineering tolerances for individual features and interfaces. Preserve them through CAD, simulation and inspection handoffs and compare scalar observations with sourced limits.
---

# Feature tolerances

1. Identify the project and design revision, part or interface, controlled characteristic, units and relevant datum, direction, load case, temperature or pose. Make one record per characteristic and condition. A specified bore diameter leaves its position, orientation and surface finish independently defined or undefined. Inventory the characteristics in scope before issuing a handoff.
2. Record the controlling requirement in the project. Use `UNDEFINED` when the project deliberately leaves the tolerance open or when the available evidence supplies no applicable range. Record the reason. Preserve that state when an agent requests a nominal geometry, mesh size, solver convergence tolerance or instrument resolution. Each of those quantities has its own purpose.
3. To propose a range, identify the engineering domain, project scale, feature size, function, mating parts and relevant process or inspection capability. A watch pivot may depend on its bearing fit. A bridge bearing seat depends on its support interface and datum. A house foundation level depends on its elevation reference. A keyboard opening depends on its switch and retention features. Derive and source a range for the actual feature if evidence permits. Keep it under a separate proposal, including its rationale. A proposal leaves the project's current requirement in effect.
4. Enter a range as `SPECIFIED` when a drawing, applicable general tolerance, governing provision or explicit project decision establishes it. Identify the revision and locator. For general tolerances, check feature class, nominal size interval and feature-specific overrides. Preserve one-sided, asymmetric and exclusive limits. For nominal plus deviations, retain the original expression in the project evidence and calculate the lower and upper limits in the same units. Keep conflicting sources visible and leave assessment open until applicability is resolved.
5. For CAD, simulation and inspection, transmit the complete project record with the source revision and feature identity. Record the receiving artifact revision and verify the recovered state, limits, units and references. If a target format cannot express the requirement, accompany the artifact with the project record. Report CAD measurements, simulation predictions and inspection observations with their distinct origins. For geometric zones, tolerance stacks, uncertainty or decision rules requiring specialist analysis, carry the source definition and refer the assessment to the discipline procedure.
6. For a scalar interval comparison, use the bundled checker below. It reads a project record and returns the complete record with a separate comparison outcome. Its result describes the supplied value only. Inspection acceptance also requires the applicable measurement method and decision rule.

## Scalar record and operation

Run `python3 "$PROJECT_ROOT/.agents/skills/feature-tolerances/scripts/assess.py" PROJECT_RECORD.json`. From an installed project use the project-root path shown above; in the source checkout, the original skill-relative command remains valid. Output is JSON on stdout. Invalid input produces a diagnostic on stderr and exit status 2. A valid comparison exits successfully, including an outside value or an open assessment. Python 3 uses only its standard library.

Illustrative project record with an intentionally open requirement:

```json
{
  "project": "Example keyboard",
  "revision": "Layout A",
  "feature": "Switch plate, opening K1",
  "characteristic": "Opening width between side faces",
  "unit": "mm",
  "requirement": {"state": "UNDEFINED", "reason": "Concept layout; switch variant remains open"}
}
```

For a specified interval use a requirement such as
`{"state":"SPECIFIED","source":"Illustrative drawing B, detail 3","range":{"lower":{"value":"2.0","inclusive":true}}}`.
This example expresses a one-sided minimum for the characteristic named in its record. Each supplied endpoint requires an explicit inclusion flag. An optional `proposal` contains `range` and `basis`. Its range uses the record's unit, as does the specified range. An optional `observation` contains `value`, `unit` and `source`. Use decimal strings. Convert observations to the record unit explicitly and preserve original values and conversion evidence in the project. Add project context such as datum or source expression as record-level fields. Use the complete returned `record` as the next handoff input.

`OPEN` means the requirement is undefined or the observation is absent. `WITHIN` and `OUTSIDE` describe the numerical comparison to the specified interval. A proposal never supplies the limits for that comparison.
