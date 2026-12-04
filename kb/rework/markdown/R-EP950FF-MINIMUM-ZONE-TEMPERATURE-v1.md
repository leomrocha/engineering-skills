# Check the reported minimum free-floating zone temperature for Case 950FF

Resource `R-EP950FF-MINIMUM-ZONE-TEMPERATURE`, revision 1.

With night ventilation and no mechanical space heating or cooling, this high-mass test returned a minimum zone temperature of −20.3 °C. The reported comparison-program spread was −20.2 to −17.8 °C.

Scope: EnergyPlus 8.3.0 Case 950FF high-mass, night-ventilated, free-floating minimum zone temperature replay

Stage: building thermal simulation desk review

Prerequisites: Confirm the source edition, record type and scope.

Exceptions: The recorded spread describes a historical inter-program comparison. It is neither a measured building result nor a project design limit.

Stop: Resolve the missing or conflicting observation before reporting a conclusion.

Output: Source-pinned disposition of the supplied record.

Acceptance: All conditions in the scoped review are met.

1. **check-conditioning** Identify the mechanical conditioning state.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass, night-ventilated, free-floating minimum zone temperature replay

   Input: conditioning

   Complete when: Matches the condition or value for the cited 950FF case.

   Linked step or source: conditioning

2. **check-minimum_zone_temperature** Read the EnergyPlus minimum zone temperature.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass, night-ventilated, free-floating minimum zone temperature replay

   Input: minimum_zone_temperature

   Complete when: Matches the condition or value for the cited 950FF case.

   Linked step or source: minimum_zone_temperature

3. **check-comparison_lower** Read the lower end of the comparison-program spread.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass, night-ventilated, free-floating minimum zone temperature replay

   Input: comparison_lower

   Complete when: Matches the condition or value for the cited 950FF case.

   Linked step or source: comparison_lower

4. **check-comparison_upper** Read the upper end of the comparison-program spread.

   Applies when: EnergyPlus 8.3.0 Case 950FF high-mass, night-ventilated, free-floating minimum zone temperature replay

   Input: comparison_upper

   Complete when: Matches the condition or value for the cited 950FF case.

   Linked step or source: comparison_upper

source_representation_sha256: 05ca779c5ed7942784889112c3426248c9268d2ef2d37d2033939e7ec9c5811f

source_representation_url: https://energyplus.net/assets/nrel_custom/eplus_files/current_testing_reports/ASHRAE140-Envelope-8.3.0-b45b06b780.pdf

Source: EnergyPlus, Testing with Building Thermal Envelope and Fabric Load Tests from ANSI/ASHRAE Standard 140-2011, EnergyPlus 8.3.0-b45b06b780, May 2015, §1.3.17, printed p. 11; §2 Results and Discussion, free-floating exceptions table, Case 950FF, printed p. 14. https://energyplus.net/assets/nrel_custom/eplus_files/current_testing_reports/ASHRAE140-Envelope-8.3.0-b45b06b780.pdf
