# Choose a frequency for individual HVAC steps

Resource `R-EP-OUTPUT-TIMESTEP`, revision 1.

Choose a frequency for individual HVAC steps

Scope: EnergyPlus v24.1.0 canonical frequency label for an HVAC variable at individual calculation steps

Stage: thermal output review

Prerequisites: Identify the model revision and intended output.

Exceptions: The record uses canonical frequency labels. Other input spellings require a prior normalization step. Scope is a request for individual HVAC steps. Other reporting goals can select other frequencies.

Stop: Freeze interpretation while the requested output or its scope is unknown.

Output: Record-level conclusion with cited release and reporting condition.

Acceptance: The tested input fields satisfy this review.

1. **item-1** Inspect the reporting frequency.

   Applies when: EnergyPlus v24.1.0 canonical frequency label for an HVAC variable at individual calculation steps

   Input: frequency

   Complete when: The request selects Detailed for this particular goal.

   Linked step or source: step-1

source_representation_sha256: c3750f886cd79203f307a881f178efb4b3619d196e3b5583b75b5a01ccde3e74

source_representation_url: https://raw.githubusercontent.com/NatLabRockies/EnergyPlus/v24.1.0/doc/input-output-reference/src/input-for-output.tex

Source: EnergyPlus, Input Output Reference, v24.1.0, Input for Output / Group – Reports / Output:Variable / Field: Reporting Frequency. https://raw.githubusercontent.com/NatLabRockies/EnergyPlus/v24.1.0/doc/input-output-reference/src/input-for-output.tex
