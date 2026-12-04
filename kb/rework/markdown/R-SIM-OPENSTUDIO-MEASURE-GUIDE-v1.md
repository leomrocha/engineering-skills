# Review source-pinned simulator evidence intake: OpenStudio Measure Writer's Reference Guide

Resource `R-SIM-OPENSTUDIO-MEASURE-GUIDE`, revision 1.

The guide describes measure.rb, measure.xml and optional tests; it explains validating user arguments and registering initial/final/NotApplicable results. Its QAQC example checks thermal-zone assignments.

Scope: OpenStudio Measure Writer’s Reference Guide input validation and reported measure-status workflow; guide edition not stated.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: No OpenStudio or EnergyPlus measure was run. Page version and redistribution terms are not stated; source bytes/code not included.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: OpenStudio Measure Writer’s Reference Guide input validation and reported measure-status workflow; guide edition not stated.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: OpenStudio Measure Writer’s Reference Guide input validation and reported measure-status workflow; guide edition not stated.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: OpenStudio Measure Writer’s Reference Guide input validation and reported measure-status workflow; guide edition not stated.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: OpenStudio Measure Writer’s Reference Guide input validation and reported measure-status workflow; guide edition not stated.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-minimum_example_argument** Compare the guide example bound.

   Applies when: OpenStudio Measure Writer’s Reference Guide input validation and reported measure-status workflow; guide edition not stated.

   Input: minimum_example_argument

   Complete when: Matches the 0-to-1 illustration in the guide.

   Linked step or source: minimum_example_argument

6. **check-maximum_example_argument** Compare the guide example bound.

   Applies when: OpenStudio Measure Writer’s Reference Guide input validation and reported measure-status workflow; guide edition not stated.

   Input: maximum_example_argument

   Complete when: Matches the 0-to-1 illustration in the guide.

   Linked step or source: maximum_example_argument

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

source_kind: software usage guide

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://natlabrockies.github.io/OpenStudio-user-documentation/reference/measure_writing_guide/

Source: National Renewable Energy Laboratory / OpenStudio, OpenStudio Measure Writer's Reference Guide, Version/edition not stated on guide page; retrieval 2026-12-03, Measure structure, user-argument validation, reporting and QAQC examples. https://natlabrockies.github.io/OpenStudio-user-documentation/reference/measure_writing_guide/
