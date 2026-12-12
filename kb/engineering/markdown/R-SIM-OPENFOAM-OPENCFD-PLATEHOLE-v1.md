# Review source-pinned simulator evidence intake: OpenFOAM Tutorial Guide: Stress analysis of a plate with a hole

Resource `R-SIM-OPENFOAM-OPENCFD-PLATEHOLE`, revision 1.

The guide defines a quarter-plate geometry (side 4 m, hole radius 0.5 m, thickness 0.5 m), plane stress, steel E=2e11 Pa, nu=0.3, and traction 10 kPa. It compares sigma_xx to an infinite-plate analytical solution and cautions that finite plate boundaries create a discrepancy.

Scope: OpenCFD Ltd. OpenFOAM.com Tutorial Guide §5.1 plate-with-hole linear-elastic steady-state stress tutorial.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: OpenCFD-hosted tutorial only. Do not conflate this source with OpenFOAM Foundation v14 or CFD Direct User Guide v14. Page version/reuse terms are not stated. No local run.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: OpenCFD Ltd. OpenFOAM.com Tutorial Guide §5.1 plate-with-hole linear-elastic steady-state stress tutorial.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: OpenCFD Ltd. OpenFOAM.com Tutorial Guide §5.1 plate-with-hole linear-elastic steady-state stress tutorial.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: OpenCFD Ltd. OpenFOAM.com Tutorial Guide §5.1 plate-with-hole linear-elastic steady-state stress tutorial.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: OpenCFD Ltd. OpenFOAM.com Tutorial Guide §5.1 plate-with-hole linear-elastic steady-state stress tutorial.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-applied_traction** Compare the source-reported value, condition and unit status.

   Applies when: OpenCFD Ltd. OpenFOAM.com Tutorial Guide §5.1 plate-with-hole linear-elastic steady-state stress tutorial.

   Input: applied_traction

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: applied_traction

6. **check-Youngs_modulus** Compare the source-reported value, condition and unit status.

   Applies when: OpenCFD Ltd. OpenFOAM.com Tutorial Guide §5.1 plate-with-hole linear-elastic steady-state stress tutorial.

   Input: Youngs_modulus

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: Youngs_modulus

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

source_kind: software verification tutorial

source_representation_retrieved: 2026-12-03

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://www.openfoam.com/documentation/tutorial-guide/5-stress-analysis/5.1-stress-analysis-of-a-plate-with-a-hole

Source: OpenCFD Ltd. / OpenFOAM, OpenFOAM Tutorial Guide: Stress analysis of a plate with a hole, OpenCFD Ltd. online Tutorial Guide, accessed 2026-12-03; version not exposed (not OpenFOAM Foundation v14 and not CFD Direct User Guide v14), §5.1 and §§5.1.1–5.1.5 (problem, mesh, boundary conditions, solver, post-processing, exercises). https://www.openfoam.com/documentation/tutorial-guide/5-stress-analysis/5.1-stress-analysis-of-a-plate-with-a-hole
