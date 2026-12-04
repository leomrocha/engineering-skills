# Review source-pinned simulator evidence intake: DAMASK 3.1.0 How-to: Stress and strain

Resource `R-SIM-DAMASK-STRESS-STRAIN-310`, revision 1.

The guide demonstrates a deformation gradient with F00=1.3 and transverse components 1/sqrt(1.3), det(F)=1, and an input stress component P00=400e6; it reports three near-equal dot products about 106153846.15. Unit for these numerical values is not stated on the page.

Scope: Published mathematical example and quantity-name intake only.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: No DAMASK run. Do not assume Pa without a stated unit, infer material behavior, or treat algebraic example as a solver validation. Project license and doc/data license are distinct; docs reuse terms not verified.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: Published mathematical example and quantity-name intake only.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: Published mathematical example and quantity-name intake only.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: Published mathematical example and quantity-name intake only.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: Published mathematical example and quantity-name intake only.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-reported_P00** Compare the source-reported value, condition and unit status.

   Applies when: Published mathematical example and quantity-name intake only.

   Input: reported_P00

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: reported_P00

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

source_kind: software worked example

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://damask-multiphysics.org/dev/documentation/how-to_guides/stress-strain.html

Source: DAMASK developers / Max Planck Institute for Sustainable Materials, DAMASK 3.1.0 How-to: Stress and strain, DAMASK 3.1.0 documentation (development docs page identifies version 3.1.0), Stress/strain definitions and uniaxial tension example. https://damask-multiphysics.org/dev/documentation/how-to_guides/stress-strain.html
