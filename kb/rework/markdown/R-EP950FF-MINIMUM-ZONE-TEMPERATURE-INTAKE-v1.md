# Review the published EnergyPlus 8.3.0 Case 950FF record without treating it as a physical observation

Resource `R-EP950FF-MINIMUM-ZONE-TEMPERATURE-INTAKE`, revision 1.

With night ventilation and no mechanical space heating or cooling, this high-mass test returned a minimum zone temperature of −20.3 °C. The reported comparison-program spread was −20.2 to −17.8 °C.

Scope: EnergyPlus 8.3.0 Case 950FF high-mass night-ventilated free-floating inter-program comparison record.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: The recorded spread describes a historical inter-program comparison. It is neither a measured building result nor a project design limit.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass night-ventilated free-floating inter-program comparison record.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass night-ventilated free-floating inter-program comparison record.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass night-ventilated free-floating inter-program comparison record.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass night-ventilated free-floating inter-program comparison record.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-minimum_zone_temperature** Compare the source-reported value, condition and unit status.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass night-ventilated free-floating inter-program comparison record.

   Input: minimum_zone_temperature

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: minimum_zone_temperature

6. **check-conditioning** Confirm the free-floating conditioning condition.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass night-ventilated free-floating inter-program comparison record.

   Input: conditioning

   Complete when: Matches Case 950FF scope.

   Linked step or source: conditioning

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

source_kind: comparative test report

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://energyplus.net/assets/nrel_custom/eplus_files/current_testing_reports/ASHRAE140-Envelope-8.3.0-b45b06b780.pdf

Source: EnergyPlus, Testing with Building Thermal Envelope and Fabric Load Tests from ANSI/ASHRAE Standard 140-2011, EnergyPlus 8.3.0-b45b06b780, May 2015, §1.3.17, printed p. 11; §2 Results and Discussion, free-floating exceptions table, Case 950FF, printed p. 14. https://energyplus.net/assets/nrel_custom/eplus_files/current_testing_reports/ASHRAE140-Envelope-8.3.0-b45b06b780.pdf
