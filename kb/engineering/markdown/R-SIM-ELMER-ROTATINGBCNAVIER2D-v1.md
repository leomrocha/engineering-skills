# Review source-pinned simulator evidence intake: Elmer FEM test case RotatingBCNavier2D

Resource `R-SIM-ELMER-ROTATINGBCNAVIER2D`, revision 1.

The test input specifies a 2D linear-elastic rotating-boundary setup, E=1e3, nu=0.3, density 1, and reference norm 5.74636514E−05; unit convention is not stated.

Scope: Test-input metadata completeness review; only use its numeric norm as a source-reported target after revision pinning.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: No Elmer run. Branch is mutable and units are unspecified, so this is not yet a reproducible benchmark record. Do not infer SI units.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: Test-input metadata completeness review; only use its numeric norm as a source-reported target after revision pinning.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: Test-input metadata completeness review; only use its numeric norm as a source-reported target after revision pinning.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: Test-input metadata completeness review; only use its numeric norm as a source-reported target after revision pinning.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: Test-input metadata completeness review; only use its numeric norm as a source-reported target after revision pinning.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-reported_reference_norm** Compare the source-reported value, condition and unit status.

   Applies when: Test-input metadata completeness review; only use its numeric norm as a source-reported target after revision pinning.

   Input: reported_reference_norm

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: reported_reference_norm

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

source_kind: software regression test

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://github.com/ElmerCSC/elmerfem/blob/devel/fem/tests/RotatingBCNavier2D/case.sif

Source: CSC – IT Center for Science / Elmer FEM, Elmer FEM test case RotatingBCNavier2D, devel branch; immutable commit not pinned in this captured source (reproducibility limitation), case.sif comments and solver/material/boundary sections; reference norm comment. https://github.com/ElmerCSC/elmerfem/blob/devel/fem/tests/RotatingBCNavier2D/case.sif
