# Review source-pinned simulator evidence intake: OpenSees Examples Primer, Example 1.1: Truss Example

Resource `R-SIM-OPENSEES-EX11`, revision 1.

The source describes a linear-elastic three-bar truss under static nodal loading and records units kips, inches, seconds; E=3000, node 4 load (100,-50), and node 4 displacement (0.530093,-0.177894) inches.

Scope: Published educational verification/example record only; source-version match and units required.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: No local OpenSees execution. A manual example is not model validation, design acceptance, or a universal result. Example content reuse terms were not established; only original paraphrase and citation are included.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: Published educational verification/example record only; source-version match and units required.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: Published educational verification/example record only; source-version match and units required.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: Published educational verification/example record only; source-version match and units required.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: Published educational verification/example record only; source-version match and units required.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-elastic_modulus** Compare the source-reported value, condition and unit status.

   Applies when: Published educational verification/example record only; source-version match and units required.

   Input: elastic_modulus

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: elastic_modulus

6. **check-node4_u_x** Compare the source-reported value, condition and unit status.

   Applies when: Published educational verification/example record only; source-version match and units required.

   Input: node4_u_x

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: node4_u_x

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

source_kind: software example

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://opensees.berkeley.edu/OpenSees/manuals/ExamplesManual/HTML/854.htm

Source: OpenSees / UC Berkeley PEER, OpenSees Examples Primer, Example 1.1: Truss Example, Primer Version 1.2, 2001-08-20 (official web example page itself is unversioned), Example 1.1; official web page; numerical values cross-checked against publisher-hosted Primer PDF, pp. 1-3. https://opensees.berkeley.edu/OpenSees/manuals/ExamplesManual/HTML/854.htm
