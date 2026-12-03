# Replay the published Case 620 comparison

Resource `R-EP620-HEAT-REPORT`, revision 1.

Replay the published Case 620 comparison

Scope: EnergyPlus 8.3.0 historical Case 620 east/west windows annual heating comparison

Stage: building thermal simulation desk review

Prerequisites: Confirm the source edition, record type and scope.

Exceptions: The recorded spread describes a historical inter-program comparison. It is neither a measured building result nor a project design limit.

Stop: Resolve the missing or conflicting observation before reporting a conclusion.

Output: Source-pinned disposition of the supplied record.

Acceptance: All conditions in the scoped review are met.

1. **item-1** Compare the annual heating from the named test row.

   Applies when: EnergyPlus 8.3.0 historical Case 620 east/west windows annual heating comparison

   Input: result

   Complete when: The reported value and unit match this case.

   Linked step or source: step-1

2. **item-2** Compare the minimum from the named test row.

   Applies when: EnergyPlus 8.3.0 historical Case 620 east/west windows annual heating comparison

   Input: minimum

   Complete when: The reported value and unit match this case.

   Linked step or source: step-2

3. **item-3** Compare the maximum from the named test row.

   Applies when: EnergyPlus 8.3.0 historical Case 620 east/west windows annual heating comparison

   Input: maximum

   Complete when: The reported value and unit match this case.

   Linked step or source: step-3

Source: EnergyPlus, Testing with Building Thermal Envelope and Fabric Load Tests from ANSI/ASHRAE Standard 140-2011, EnergyPlus 8.3.0-b45b06b780, May 2015, 2 Results and Discussion, exceptions table, test 620, annual heating. https://energyplus.net/assets/nrel_custom/eplus_files/current_testing_reports/ASHRAE140-Envelope-8.3.0-b45b06b780.pdf
