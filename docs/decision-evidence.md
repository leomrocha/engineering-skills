# Verify engineering choices against independent evidence

The project caller passes claims and characteristics to `harness.decisions.produce_characteristic_delivery`. The function returns findings and proposed methods. It grants no authority to alter the project.

```mermaid
flowchart TD
    O[Observation and acceptance limit] --> I{Independent evidence?}
    I -->|No| G[Recover evidence for this comparison]
    I -->|Yes| L[Compare the quantity at the stated conditions]
    L -->|Passing sample| R[Check range coverage when the task requires it]
    L -->|Failure| F[Keep the defect]
    F --> A[Check constraints and exclusions for each option]
    A -->|Missing proof| T[Retest the specific constraint]
    A -->|One supported option and no unresolved choice| P[Propose a method within advisory scope]
```

## Identify the original observation

Give each measurement and acceptance rule its own source locator. Keep the same `evidence_id` or `original_digest` on copies of one observation. The evaluator checks these identities and the source revision or content digest with the locator. Distinct claim IDs alone cannot turn one measurement into an independent acceptance limit. The evaluator cannot identify aliases that lack shared provenance.

## Check the range of operation

Set `limit_check.whole_range` to `true` for a requirement that holds throughout a range. Supply `coverage_claim_id` for an independent claim with the same scope and conditions, a source locator and revision, `use="coverage"`, Boolean `value=true` and a `reason` explaining how the investigation covers the range. The engineer verifies the reasoning. The software checks the supplied record. Without the record, a passing sample gives `point_verdict="PASS"` and the range verdict stays `UNKNOWN`. A failing sample disproves the universal requirement.

## Check the basis for rejection

For a qualitative exclusion, list the observed claim in both `claim_ids` and `constraint_claim_ids`. Give the expected value in `constraint_checks`. Explain why the requirement matters in `constraint_rationale`. For example, a technician must reach a control during replacement. A test reports `access=false` against `constraint_checks={"access": true}`. The evaluator retains the contrary observation and rationale in `exclusion_basis`. A numeric adjustment instead compares available travel against the required change.

When a source loses applicability, inspect `open_alternatives`, recover the missing observation and repeat the assessment. The evaluator keeps the original defect and withholds selection while an unresolved alternative can change the choice. The evaluator retains the caller's unsupported rejection reason in `reported_reason`.
