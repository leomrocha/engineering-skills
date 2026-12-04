# Review source-pinned simulator evidence intake: OOF2 2.4.0 software and testing documentation

Resource `R-SIM-NIST-OOF2-240`, revision 1.

NIST describes OOF2 for image-based microstructure property calculations and lists separate command-line and GUI test harnesses. The documentation says required software includes Python >=3.10 and several numerical/GUI dependencies.

Scope: Software capability and installation-test discovery only.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: No OOF2 test was run. A software test harness is not material validation. NIST software notice applies to software; rights in separate documentation and datasets are not inferred. No download redistributed.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: Software capability and installation-test discovery only.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: Software capability and installation-test discovery only.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: Software capability and installation-test discovery only.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: Software capability and installation-test discovery only.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-required_python_version** Compare the source-reported value, condition and unit status.

   Applies when: Software capability and installation-test discovery only.

   Input: required_python_version

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: required_python_version

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

source_kind: software documentation

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://www.ctcms.nist.gov/oof/oof2/

Source: NIST Center for Theoretical and Computational Materials Science, OOF2 2.4.0 software and testing documentation, OOF2 2.4.0; download record identifies archive MD5 f7e47e137fa6b2709d69410a9455ef1e, Version 2.4.0, system requirements, tests and software notice sections. https://www.ctcms.nist.gov/oof/oof2/
