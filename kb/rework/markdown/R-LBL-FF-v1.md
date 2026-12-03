# Review quantities in a free-floating BESTEST comparison

Resource `R-LBL-FF`, revision 1.

Review quantities in a free-floating BESTEST comparison

Scope: lbl_bestest_free_float

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Annual free-floating comparison to Standard 140-2007. No measured-building validation or numerical temperature range is claimed here.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: All listed checks pass within the stated decision scope.

1. **item-s1** Identify the free-floating simulation case.

   Applies when: lbl_bestest_free_float

   Input: Case selection and boundary conditions.

   Complete when: The comparison uses the free-floating case.

   Linked step or source: s1

2. **item-s2** Locate annual mean and extreme hourly temperatures.

   Applies when: lbl_bestest_free_float

   Input: Zone air temperature series or result table.

   Complete when: The mean, minimum and maximum hourly integrated temperatures are identified.

   Linked step or source: s2

indexed_statement: For free-floating cases, compare annual mean zone air temperature and the minimum and maximum hourly integrated zone air temperature over the year.

source_limit: Annual free-floating comparison to Standard 140-2007. No measured-building validation or numerical temperature range is claimed here.

Source: Lawrence Berkeley National Laboratory, Modelica Buildings: ThermalZones.Detailed.Validation.BESTEST, Buildings library v6.0.0, Information, comparison quantities, free floating cases. https://simulationresearch.lbl.gov/modelica/releases/v6.0.0/help/Buildings_ThermalZones_Detailed_Validation_BESTEST.html
