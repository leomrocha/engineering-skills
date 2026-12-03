# Route a suspicious master-block history value for remeasurement

Resource `R-SPEC-31-HISTORY`, revision 1.

Route a suspicious master-block history value for remeasurement

Scope: NIST master block with a suspicious history point

Stage: NIST master block with a suspicious history point

Prerequisites: Review master id for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Remeasure the suspicious value before treating it as drift.

Output: Compare the repeat with the history before judging stability.

Acceptance: Compare the repeat with the history before judging stability.

1. **item-master_id** Review master id for this case.

   Applies when: NIST master block with a suspicious history point

   Input: master id

   Complete when: Record identifies master id.

   Linked step or source: master_id

2. **item-suspect_result** Review suspect result for this case.

   Applies when: NIST master block with a suspicious history point

   Input: suspect result

   Complete when: Record identifies suspect result.

   Linked step or source: suspect_result

3. **item-remeasurement_recorded** Review remeasurement recorded for this case.

   Applies when: NIST master block with a suspicious history point

   Input: remeasurement recorded

   Complete when: remeasurement recorded agrees with True.

   Linked step or source: remeasurement_recorded

interpretation: The NIST program updates the history of a master block and remeasures suspicious results. Confirmed drift calls for a projected length at the comparison date or replacement of the block.

source_representation_url: https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=820735

Source: NIST, The Gage Block Handbook, Monograph 180, publisher copy 820735, 4.5, first test of the measurement assurance program, p. 66. https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=820735
