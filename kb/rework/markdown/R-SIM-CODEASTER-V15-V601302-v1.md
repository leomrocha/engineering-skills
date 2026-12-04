# Review source-pinned simulator evidence intake: SSNA302: Plaque circulaire simplement appuyée soumise à pression

Resource `R-SIM-CODEASTER-V15-V601302`, revision 1.

The pinned case models a simply supported circular elastic plate with pressure using a geometrically nonlinear solid model. The listed parameters include E=200000 MPa, nu=0.3, radius=10 mm, thickness=1 mm, and pressure 222.72 N/mm². The SAMCEF solid-volume comparison reports center deflection −1.441838E−3 mm.

Scope: Code_Aster V15 validation-case intake and exact published-condition comparison only.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: No Code_Aster run. The PDF reports a SAMCEF reference and Code_Aster outputs; these are separate from physical validation and design acceptance. Other thin-shell/option results differ and must not be merged. Manual PDF states GNU FDL; source bytes not distributed.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: Code_Aster V15 validation-case intake and exact published-condition comparison only.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: Code_Aster V15 validation-case intake and exact published-condition comparison only.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: Code_Aster V15 validation-case intake and exact published-condition comparison only.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: Code_Aster V15 validation-case intake and exact published-condition comparison only.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-plate_radius** Compare the source-reported value, condition and unit status.

   Applies when: Code_Aster V15 validation-case intake and exact published-condition comparison only.

   Input: plate_radius

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: plate_radius

6. **check-pressure** Compare the source-reported value, condition and unit status.

   Applies when: Code_Aster V15 validation-case intake and exact published-condition comparison only.

   Input: pressure

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: pressure

7. **check-reported_center_deflection** Compare the source-reported value, condition and unit status.

   Applies when: Code_Aster V15 validation-case intake and exact published-condition comparison only.

   Input: reported_center_deflection

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: reported_center_deflection

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

source_kind: software validation case

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://code-aster.org/doc/v15/man_v/v6/v6.01.302.pdf

Source: EDF R&D / Code_Aster, SSNA302: Plaque circulaire simplement appuyée soumise à pression, Code_Aster V15; PDF date 2013-09-24; key V6.01.302; revision hash 0d8478d4643d, §§2–6, printed pp. 2–6 (test setup and SAMCEF reference); §§7–9 pp. 7–9 (alternate option result); GNU FDL notice p. 1. https://code-aster.org/doc/v15/man_v/v6/v6.01.302.pdf
