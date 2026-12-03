# Review a validation comparison in its intended environment

Resource `R-SEH-VALIDATION-RESULT`, revision 1.

Review a validation comparison in its intended environment

Scope: stakeholder validation result review

Stage: stakeholder validation result review

Prerequisites: Locate the expected capability in the validation plan.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Obtain the missing comparison or operating condition.

Output: Prepare the validation report for stakeholder review.

Acceptance: All named checks are supported in this project record.

1. **check-expected** Locate the expected capability in the validation plan.

   Applies when: stakeholder validation result review

   Input: expected

   Complete when: The expected result is identified.

   Linked step or source: expected

2. **check-environment** Identify the environment represented.

   Applies when: stakeholder validation result review

   Input: environment

   Complete when: An environment record is present.

   Linked step or source: environment

3. **check-result_ref** Locate the observed result and procedures used.

   Applies when: stakeholder validation result review

   Input: result ref

   Complete when: The observation record is retrievable.

   Linked step or source: result_ref

4. **check-agrees** Compare the observation with the expected result.

   Applies when: stakeholder validation result review

   Input: agrees

   Complete when: The responsible reviewer records agreement.

   Linked step or source: agrees

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §5.4.1.2.3, Analyze Product Validation Results, pp. 103–104. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
