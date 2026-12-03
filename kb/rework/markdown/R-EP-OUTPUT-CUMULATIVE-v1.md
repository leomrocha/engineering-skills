# Compare final cumulative and run-period meter totals

Resource `R-EP-OUTPUT-CUMULATIVE`, revision 1.

Compare final cumulative and run-period meter totals

Scope: EnergyPlus v24.1.0 same environment and meter, exact synthetic reporting comparison in joules

Stage: thermal output review

Prerequisites: Identify the model revision and intended output.

Exceptions: Exact comparison of synthetic integers without rounding. Actual output precision and case identity must be resolved separately. A project meter observation is outside scope.

Stop: Freeze interpretation while the requested output or its scope is unknown.

Output: Record-level conclusion with cited release and reporting condition.

Acceptance: The tested input fields satisfy this review.

1. **item-1** Compare the totals for the pinned environment and meter.

   Applies when: EnergyPlus v24.1.0 same environment and meter, exact synthetic reporting comparison in joules

   Input: final_cumulative

   Complete when: The fixture reports equal energy values in joules.

   Linked step or source: step-1

source_representation_sha256: c3750f886cd79203f307a881f178efb4b3619d196e3b5583b75b5a01ccde3e74

source_representation_url: https://raw.githubusercontent.com/NatLabRockies/EnergyPlus/v24.1.0/doc/input-output-reference/src/input-for-output.tex

Source: EnergyPlus, Input Output Reference, v24.1.0, Input for Output / Group – Reports / Output:Meter:Cumulative and Output:Meter:Cumulative:MeterFileOnly, introductory comparison. https://raw.githubusercontent.com/NatLabRockies/EnergyPlus/v24.1.0/doc/input-output-reference/src/input-for-output.tex
