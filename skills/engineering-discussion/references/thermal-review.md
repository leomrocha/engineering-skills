# Building thermal simulation handoff

1. From authorized architect discussion, select local retrieval for the proposed comparison. Identify the decision, model version, climate or weather period, building use, controls, named output, units and operating conditions. State which inputs come from the project, which results come from a publication and which observations are synthetic test data. Use `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/resources.py --db "$PROJECT_ROOT/RUNTIME_PATH/kb/engineering/engineering.sqlite3" discover` and `get` with the pinned snapshot `building-thermal-01`. `RUNTIME_PATH` is the value `runtime_path` of `.engineering-skills/binding.json`. Follow its exact scope and source locator.

2. For EnergyPlus v24.1.0, select `R-THERM-WEATHER-RUN`. For a weather-file request check the SimulationControl weather-run flag and the included RunPeriod. Design-day sizing has a separate purpose. Ask for any missing period before handing the run specification to its operator.

3. For an OpenStudio Measure, check the expected argument type and the bounds defined for that argument. The v1 fractional example in the Measure Writer’s Reference Guide accepts a dimensionless value from 0 through 1. Replay that example with `R-THERM-OS-FRACTION`. Other arguments use their own contracts.

4. For diagnostic comparisons under informative Annex B9.2.4 of Addendum a to ASHRAE 140-2017, select `R-THERM-B9-OUTPUTS`. Record which specified outputs are available and whether all of those were compared. Investigate discrepancies. For the Modelica Buildings library v6.0.0 plotting procedure, select `R-THERM-LBL-STANDARD`. Its reference edition is Standard 140-2007.

5. For NREL BESTEST-EX Table 1, select `R-THERM-EX-AIRSEAL` only for the C1H L200 minus L210EXC1H air-sealing comparison. The example bounds are 12.43–24.16 million Btu/y of annual gas savings. The three published reference-program results are 20.28, 18.93 and 18.15 million Btu/y. Cite these as published simulated results. Use a separate, project-owned record for a site observation and its measurement period.

6. Send the selected ID, resource revision, snapshot, exact scope and supplied facts to `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/resources.py --db "$PROJECT_ROOT/RUNTIME_PATH/kb/engineering/engineering.sqlite3" evaluate` on stdin. Return outcome, evidence origin, source edition, locator, case conditions, units, missing facts and owner. Refer conflicting inputs to the owner. For an out-of-scope benchmark select a suitable case. A completed field check supports the named comparison; a project simulation requires separate authorization and execution.

For an EnergyPlus v24.1.0 HVAC output requested at individual calculation steps, check the canonical reporting-frequency label with `R-EP-OUTPUT-TIMESTEP`. The label is `Detailed`. `Timestep` is a distinct reporting choice. Record the requested interval, model version and variable.

For the EnergyPlus 8.3.0 Case 950FF replay, report the simulated minimum and the comparison-program range separately. Under high-mass, night-ventilated, free-floating conditions, the report gives −20.3 °C, which is 0.1 °C below the comparison range of −20.2 to −17.8 °C. A passing replay confirms the transcription. Keep a field measurement, its sensor conditions and its project decision separate.
