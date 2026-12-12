# Review a BESTEST-EX example calibration input set

Resource `R-EX-CAL`, revision 1.

Review a BESTEST-EX example calibration input set

Scope: bestest_ex_c1h

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: C1H base-case gas consumption; example acceptance bounds apply only to this calibration exercise. Table 1 does not give an EnergyPlus build.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: All listed checks pass within the stated decision scope.

1. **item-s1** Identify the reference programs and scenario.

   Applies when: bestest_ex_c1h

   Input: Scenario definition and model inputs.

   Complete when: Reference programs use equivalent explicit inputs.

   Linked step or source: s1

2. **item-s2** Trace the synthetic base bill to the reference output average.

   Applies when: bestest_ex_c1h

   Input: Inputs and reference program output records.

   Complete when: The bill is identified as synthetic and derived from the program means.

   Linked step or source: s2

indexed_statement: For a calibration scenario the reference programs use equivalent explicit inputs. Their mean supplies synthetic base-case utility bills.

source_limit: C1H base-case gas consumption; example acceptance bounds apply only to this calibration exercise. Table 1 does not give an EnergyPlus build.

Source: NREL, Building Energy Simulation Test for Existing Homes (BESTEST-EX): Instructions for Implementing the Test Procedure, Calibration Test Reference Results, and Example Acceptance-Range Criteria, NREL/TP-5500-52414, August 2011, Appendix B, BESTEST-EX Methodology, step 2(a)(i)-(iii). https://www.osti.gov/servlets/purl/1025059
