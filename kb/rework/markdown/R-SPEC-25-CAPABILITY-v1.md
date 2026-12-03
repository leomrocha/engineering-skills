# Select a capability index sensitive to the nearer limit

Resource `R-SPEC-25-CAPABILITY`, revision 1.

Select a capability index sensitive to the nearer limit

Scope: two-sided normal stable process with potentially off-center mean

Stage: two-sided normal stable process with potentially off-center mean

Prerequisites: Review stable process for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Revisit the assumptions or use the index that accounts for centering.

Output: Compare the nearer limit with process variation using Cpk.

Acceptance: Compare the nearer limit with process variation using Cpk.

1. **item-stable_process** Review stable process for this case.

   Applies when: two-sided normal stable process with potentially off-center mean

   Input: stable process

   Complete when: stable process agrees with True.

   Linked step or source: stable_process

2. **item-normal_model_supported** Review normal model supported for this case.

   Applies when: two-sided normal stable process with potentially off-center mean

   Input: normal model supported

   Complete when: normal model supported agrees with True.

   Linked step or source: normal_model_supported

3. **item-index_for_off_center_mean** Review index for off center mean for this case.

   Applies when: two-sided normal stable process with potentially off-center mean

   Input: index for off center mean

   Complete when: index for off center mean agrees with Cpk.

   Linked step or source: index_for_off_center_mean

interpretation: Cp describes specification width relative to process spread. For an off-center mean Cpk uses the smaller distance to either specification limit.

source_representation_url: https://www.itl.nist.gov/div898/handbook/pmc/section1/pmc16.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 6.1.6, What is Process Capability? Cp and Cpk definitions. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
