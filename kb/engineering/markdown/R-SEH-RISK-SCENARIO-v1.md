# Describe a technical risk scenario

Resource `R-SEH-RISK-SCENARIO`, revision 1.

Describe a technical risk scenario

Scope: technical risk scenario record

Stage: technical risk scenario record

Prerequisites: Describe the initiating event and resulting scenario.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Obtain the missing scenario or assessment.

Output: Refer the characterized scenario to risk management.

Acceptance: All named checks are supported in this project record.

1. **check-scenario** Describe the initiating event and resulting scenario.

   Applies when: technical risk scenario record

   Input: scenario

   Complete when: The scenario is specific.

   Linked step or source: scenario

2. **check-likelihood_basis** Record the likelihood and its uncertainty.

   Applies when: technical risk scenario record

   Input: likelihood basis

   Complete when: A likelihood basis is supplied.

   Linked step or source: likelihood_basis

3. **check-consequence_basis** Record consequences and their uncertainty.

   Applies when: technical risk scenario record

   Input: consequence basis

   Complete when: A consequence assessment is supplied.

   Linked step or source: consequence_basis

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §6.4, Figures 6.4-1 and 6.4-2, p. 139. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
