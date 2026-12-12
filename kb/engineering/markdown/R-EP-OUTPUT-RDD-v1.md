# Check a request against the model’s available output name

Resource `R-EP-OUTPUT-RDD`, revision 1.

Check a request against the model’s available output name

Scope: EnergyPlus v24.1.0 exact dictionary-spelling review of one regular output variable

Stage: thermal output review

Prerequisites: Identify the model revision and intended output.

Exceptions: Exact token comparison in a prepared reporting record. It does not validate the parser’s accepted spelling variants. The case uses an already available RDD record. It does not execute EnergyPlus or imply that all models expose the same variables.

Stop: Freeze interpretation while the requested output or its scope is unknown.

Output: Record-level conclusion with cited release and reporting condition.

Acceptance: The tested input fields satisfy this review.

1. **item-1** Compare the requested variable and its retrieved dictionary entry.

   Applies when: EnergyPlus v24.1.0 exact dictionary-spelling review of one regular output variable

   Input: name

   Complete when: The two variable names match.

   Linked step or source: step-1

source_representation_sha256: c3750f886cd79203f307a881f178efb4b3619d196e3b5583b75b5a01ccde3e74

source_representation_url: https://raw.githubusercontent.com/NatLabRockies/EnergyPlus/v24.1.0/doc/input-output-reference/src/input-for-output.tex

Source: EnergyPlus, Input Output Reference, v24.1.0, Input for Output / Group – Reports / Variable Dictionary Reports; Output:Variable / Field: Variable Name. https://raw.githubusercontent.com/NatLabRockies/EnergyPlus/v24.1.0/doc/input-output-reference/src/input-for-output.tex
