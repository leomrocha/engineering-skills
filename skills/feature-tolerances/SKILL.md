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
7. For a sourced characteristic decision, compare limits only when the observation and limit name the same quantity, unit, datum and operating conditions. Supply the limit direction and, when available, asymmetric uncertainty magnitudes in the same unit. A missing uncertainty remains unstated. Keep the point verdict when its uncertainty interval crosses a limit, and leave the limit verdict open unless an applicable decision rule resolves that interval.
8. Derive a corrective method only from a cited method claim. For a one-to-one adjustment, verify available travel against the observed quantity, datum, unit and operating conditions. Cite separate, revision-bound claims for the interface or protected-feature constraints. Exclude incomplete evidence groups. A caller's `feasible`, `compatible` or `supported` flags do not establish those facts. Keep equal feasible alternatives unresolved. Preserve a supported defect finding when a method or sizing input remains open, and preserve an owner-reserved choice without selecting it.

## Scalar record and operation

Set `SKILL_DIR` to the directory containing the active `SKILL.md`. In the source checkout, `SKILL_DIR` is `skills/feature-tolerances`. In a native Codex or Claude package, `SKILL_DIR` is `plugins/engineering-skills/skills/feature-tolerances`. Run `uv run --offline --no-sync python -B "$SKILL_DIR/scripts/assess.py" PROJECT_RECORD.json`. Output is JSON on stdout. Invalid input produces a diagnostic on stderr and exit status 2. The legacy scalar command exits 0 for a valid comparison, including an outside value or open assessment. The assessor uses only Python's standard library.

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
This example expresses a one-sided minimum for the characteristic named in its record. Each supplied endpoint requires an explicit inclusion flag. An optional `proposal` contains `range` and `basis`. Its range uses the record's unit, as does the specified range. An optional `observation` contains `value`, `unit`, `source` and `uncertainty`. The field `uncertainty` is one magnitude, or an object with the magnitudes `lower` and `upper`, in the unit of the record. The object can also hold one magnitude `value` for both sides, and `unit`, which equals the unit of the observation. The checker converts no coverage factor and names it as unused. Use decimal strings. Convert observations to the record unit explicitly and preserve original values and conversion evidence in the project. Add project context such as datum, temperature or source expression as record-level fields. State the same field in `observation` to compare it: a different value gives `OPEN`. Use the complete returned `record` as the next handoff input.

`OPEN` means that the requirement is undefined, that a value of the comparison is absent, that the observation and the record state different conditions, or that the uncertainty interval crosses a limit. `WITHIN` and `OUTSIDE` describe the numerical comparison of the whole uncertainty interval to the specified interval. A proposal never supplies the limits for that comparison.

The result holds four more fields. Report all four with the outcome.

- `reason`: the values, the limits and the cause of the outcome. The text names each absent field and each unused field.
- `point_status`: the outcome of the value alone, without its uncertainty. The field is present when a value and a limit exist.
- `missing_fields`: each field without a value. An empty text counts as absent. An absent field gives no error, and the checker adds no value for it.
- `unused_fields`: each record field that no rule of the comparison reads, for example a record-level `uncertainty`, a `datum` that the observation does not state, or a key with a spelling error.

## Explicit rule selection

Use the optional `--rules RULES.json` only when the project chooses a sourced rule configuration. The positional project record and the no-option scalar CLI keep their existing format and result. The rules file is a JSON array. Each rule has a unique `id`, `state`, exact `selection`, bounded `size_interval`, signed `range`, and source identity. A usable rule has `state: "SPECIFIED"`. A rule with another state cannot resolve the assessment.

Every selection has these exact string fields: `characteristic`, `feature`, `material`, `quality`, `purpose`, `scale`, and `unit`. The checker compares each field exactly. The record must provide all seven fields. The checker does not infer a material, quality, purpose, scale, unit, or characteristic.

Each `size_interval` has inclusive or exclusive `lower` and `upper` decimal endpoints. For `measurement.type: "mating_fit"`, the checker requires `selection.characteristic: "mating_fit"`, a shared nonempty `measurement.axis` for the male and opening dimensions, and positive male and opening values. The checker selects the interval using `measurement.opening` and computes `measurement.male - measurement.opening` with `Decimal`. For `measurement.type: "scalar"`, the checker rejects `selection.characteristic: "mating_fit"`, selects the interval using the explicit `measurement.size` field, and compares `measurement.value` with the signed rule `range`. The measurement and selection units must match. Each other field of the measurement, for example `datum` or `temperature`, is compared with the same field of the record or of the selection: a different value gives `OPEN`. An optional `measurement.uncertainty` has the form of `observation.uncertainty`, and the outcome also holds `reason`, `point_status`, `missing_fields` and `unused_fields`.

Each rule's `source` gives `id`, `title`, `revision`, and `locator`; `url` is optional. The result returns that source identity, the selected rule ID, size interval selection value, signed observation and signed limits. Mating-fit output also reports `fit_condition`: positive male-minus-opening means `INTERFERENCE`, negative means `CLEARANCE`, and zero means `CONTACT`. `WITHIN` and `OUTSIDE` compare the observed value with the one selected rule's signed `range`.

The checker returns `OPEN`, `resolved: false`, and exit status 1 when the record lacks selection or measurement fields, no rule matches, multiple rules match, a potentially matching rule is incomplete, the state of a matching rule is not `SPECIFIED`, the uncertainty interval crosses a limit, the measurement and the record state different conditions, or source identity is missing. The checker uses no physical default and no generic reference band. A record with `requirement.state: "SPECIFIED"` uses its existing scalar requirement and bypasses external rule selection. A record with a `requirement.state` other than `SPECIFIED` and `UNDEFINED` remains `OPEN`. Malformed JSON or invalid rule syntax returns exit status 2.

The following values form an isolated fixture. They are not tolerance recommendations or defaults.

```json
[
  {
    "id": "fixture-tenon-fit",
    "state": "SPECIFIED",
    "selection": {
      "characteristic": "mating_fit",
      "feature": "tenon_mortise",
      "material": "fixture_softwood",
      "quality": "fixture_hand_fit",
      "purpose": "fixture_joinery",
      "scale": "fixture_small_joint",
      "unit": "mm"
    },
    "size_interval": {
      "lower": {"value": "1", "inclusive": true},
      "upper": {"value": "10", "inclusive": true}
    },
    "range": {
      "lower": {"value": "0.2", "inclusive": true},
      "upper": {"value": "0.4", "inclusive": true}
    },
    "source": {
      "id": "fixture-drawing-1",
      "title": "Fixture drawing",
      "revision": "A",
      "locator": "detail 1"
    }
  }
]
```

Save the record separately and run `uv run --offline --no-sync python -B "$SKILL_DIR/scripts/assess.py" PROJECT_RECORD.json --rules RULES.json`. For example:

```json
{
  "project": "Fixture project",
  "revision": "A",
  "selection": {
    "characteristic": "mating_fit",
    "feature": "tenon_mortise",
    "material": "fixture_softwood",
    "quality": "fixture_hand_fit",
    "purpose": "fixture_joinery",
    "scale": "fixture_small_joint",
    "unit": "mm"
  },
  "measurement": {
    "type": "mating_fit",
    "male": "5.3",
    "opening": "5.0",
    "axis": "fixture insertion axis X",
    "unit": "mm",
    "source": "Fixture measurement 1"
  },
  "requirement": {"state": "UNDEFINED", "reason": "Fixture selects a sourced rule at assessment"}
}
```

This fixture selects size from the `5.0 mm` opening and calculates `+0.3 mm` male-minus-opening. The checker reports `WITHIN` and `INTERFERENCE` because the fixture rule's signed range contains `+0.3 mm`. Changing a selector field, removing source identity, or adding a second matching rule returns `OPEN` with exit status 1. A multi-metre member length needs its own `characteristic`, `feature`, `purpose`, `scale`, size interval, and sourced rule. A joinery-fit rule cannot assess member length.

Before comparison match the subject, quantity, unit, reference frame and conditions to the duty. State the conversion source or withhold the affected conclusion. Keep contrary evidence visible within its access scope.
