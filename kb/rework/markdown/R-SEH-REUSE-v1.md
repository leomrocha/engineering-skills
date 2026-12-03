# Screen a proposed reused product

Resource `R-SEH-REUSE`, revision 1.

Screen a proposed reused product

Scope: existing product reuse evaluation

Stage: existing product reuse evaluation

Prerequisites: Identify the candidate and its documentation.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Obtain evidence for the new application.

Output: Return the screening result to the make/buy/reuse decision maker.

Acceptance: All named checks are supported in this project record.

1. **check-product** Identify the candidate and its documentation.

   Applies when: existing product reuse evaluation

   Input: product

   Complete when: A candidate configuration is pinned.

   Linked step or source: product

2. **check-specs_fit** Compare the current specifications to candidate evidence.

   Applies when: existing product reuse evaluation

   Input: specs fit

   Complete when: The assessor finds the specifications supported.

   Linked step or source: specs_fit

3. **check-env_fit** Compare the new operating conditions to the candidate evidence.

   Applies when: existing product reuse evaluation

   Input: env fit

   Complete when: The assessor finds the environment covered.

   Linked step or source: env_fit

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §5.1.1.1, Inputs Needed If Reusing an End Product, p. 80. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
