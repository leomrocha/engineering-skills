# Verify engineering retrieval in native clients

Give the question alone to each client in a fresh native session. Record the skill selection, MCP request arguments, result identifiers and citations. Compare the answer against the separate checks for its case. Record Codex and Claude Code independently.

## Structural calculation

**Question.** Column B2 has a quasi-permanent vertical load of 4.2 MN on a 2 m × 2 m footing. What is the average applied ground pressure? Show the calculation and cite the source.

**Evidence and checks.** Select structural engineering and Knowledge Search. Read `R-JRC-B2-PRESSURE`, revision 1, and cite statement `JRC-B2-PRESSURE`. Divide 4.2 MN by the 4 m² area to obtain 1.05 MPa. Label the result average applied pressure. The result gives no assessment of site suitability or bearing resistance. [JRC89037 (2014), §5.5.1, printed pp. 140–141](https://eurocodes.jrc.ec.europa.eu/sites/default/files/2022-06/1110_WS_EC2.pdf#page=153).

## Architectural programming

**Question.** I have a list of rooms and usable areas for a building brief. What area term should I use for the room schedule, and how does it differ from total gross area? Cite your definition.

**Evidence and checks.** Select architecture and Knowledge Search. Retrieve `ARCH-WBDG-NET-ASSIGNABLE-AREA` from the copy of *Architectural Programming* retrieved on 2026-12-03. Identify the area assigned to specified space uses and keep total gross area separate. Give the locator in step 5, “Determine Quantitative Requirements.” Keep the publisher date unknown. [WBDG Architectural Programming](https://www.wbdg.org/resources/architectural-programming).

## Systems verification

**Question.** Our team is about to start planned product verification. What should we review first, and where does the handbook place that review?

**Evidence and checks.** Select systems engineering and Knowledge Search. Retrieve `R-SEH-VERIFY-READY`, revision 1, and the exact handbook source. Obtain the steps and readiness checklist through MCP. Identify which readiness checks affect starting the planned work. Leave actual project readiness open if observations are missing. [NASA Systems Engineering Handbook, §5.3.1.2.1, pp. 92–93](https://www.nasa.gov/reference/systems-engineering-handbook/).

## Remaining release-profile cases

Use the question column as the complete prompt for each case. Treat the role, record and checks as expected evidence. Keep the evidence outside the prompt. The three preceding cases supply the architect and structural engineer prompts and a separate systems verification case.

| Release profile | Question | Expected evidence and scope |
| --- | --- | --- |
| Mechanical engineer | The sender and receiver report different lengths for the same machined feature after a STEP exchange. How should I check the discrepancy? | Read `R-STEP-PROP` revision 1. Match the geometry property and units, then compare the absolute difference with the agreed tolerance. Ask for a missing tolerance. [NIST AMS 200-10, Update 6, §6.3, p. 56](https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=930478) |
| Civil engineer | We have drafted a highway traffic-system requirement but have not selected a verification method. At which stage should we assign it? | Read `R-FHWA-REQUIREMENTS-METHOD-AT-AUTHORING` revision 1. Identify the requirements authoring stage and the missing method. [FHWA Systems Engineering for Intelligent Transportation Systems, fourth generation, December 2022, §3.3.6](https://ops.fhwa.dot.gov/seits/sections/section3/3_3_6.html) |
| Electrical engineer | The cable assembly number on the acceptance test report differs from the number on the harness we are reviewing. What must we reconcile? | Read `R-NASA-HARNESS-ASSEMBLY-LINK` revision 1. Compare the test record assembly with the reviewed assembly. Keep the acceptance decision open while the IDs disagree. [NASA-STD-8739.4A Change 4, §18.2.5, printed p. 75](https://standards.nasa.gov/sites/default/files/standards/NASA/A/4/nasa-std-87394a_w_change_4_0.pdf) |
| Electronics engineer | Can a cable harness acceptance record alone establish that the board meets its signal-integrity limits? What evidence is missing? | Use `R-NASA-HARNESS-ASSEMBLY-LINK` revision 1 to establish the scope of the assembly trace check. Identify the circuit-specific limits and verification evidence as missing. The current case has no pinned board-level signal-integrity procedure. [NASA-STD-8739.4A Change 4, §18.2.5, printed p. 75](https://standards.nasa.gov/sites/default/files/standards/NASA/A/4/nasa-std-87394a_w_change_4_0.pdf) |
| Building construction engineer | Our commissioning procedure names the equipment but omits the expected result. What should we establish before the check? | Read `R-CX-CHECK-READINESS` revision 1. Identify the system and specification, then state the required expected result. Keep actual readiness conditional on the supplied records. [WBDG Commissioning Documents, Documentation Contents / Commissioning Specifications, publisher copy retrieved 2026-12-03](https://legacy.wbdg.org/building-commissioning/commissioning-documents) |
| CAD expert | Two teams use the same coordinates but have not recorded a common unit convention. What should we check first? | Read `R-E10-COORDINATE-UNITS` revision 1. Identify the controlling coordinate document and evidence of the unit and coordinate convention before judging agreement. No model files accompany this case. [ECSS-E-ST-10C Rev.1, 15 February 2017, §5.6.5(a–b), p. 35](https://ecss.nl/wp-content/uploads/2017/02/ECSS-E-ST-10C-Rev.1%2815February2017%29.pdf) |
| Simulation expert | I have verified a model in one range of conditions and want to use it beyond that range. What should the model record show? | Read `R-NASA-MS-VERIFICATION-DOMAIN` revision 1. Identify the model version and refer to the record of its verification domain. Keep the proposed new use open until the applicable evidence supports it. [NASA-STD-7009B, §4.2.3.2, M&S 16, printed p. 28](https://standards.nasa.gov/sites/default/files/standards/NASA/B/1/NASA-STD-7009B-Final-3-5-2024.pdf) |
| Independent technical reviewer | The system team says product verification can start. Which records should I inspect before accepting that claim? | Read `R-SEH-VERIFY-READY` revision 1. Reconcile the article and the test-readiness evidence against its checklist. Keep a readiness recommendation within the reader’s review role. [NASA/SP-2016-6105 Rev. 2, §5.3.1.2.1, pp. 92–93](https://www.nasa.gov/reference/5-3-product-verification/) |
| Research clerk | The project cited the 2007 NASA handbook for product verification. Where does that edition describe the check? | Read `R-NASA-VER-2007` revision 1. Return the pinned 2007 edition, the comparison to specified requirements, and the exact page. [NASA/SP-2007-6105 Rev. 1, §5.3, PDF p. 101](https://ntrs.nasa.gov/api/citations/20080008301/downloads/20080008301.pdf) |
| Knowledge-base curator | A colleague wants to cite the reference-standard edition that the Buildings library v6.0.0 BESTEST script describes. How should I record the evidence? | Read `R-THERM-LBL-STANDARD` revision 1. Keep the Buildings library version, the edition the script reports, and the source locator as separate evidence fields. Check the governing edition separately when the project needs it. [LBNL Buildings v6.0.0 BESTEST documentation, Information / paragraph before comparison quantity list](https://simulationresearch.lbl.gov/modelica/releases/v6.0.0/help/Buildings_ThermalZones_Detailed_Validation_BESTEST.html) |
