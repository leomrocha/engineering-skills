# Triage a verification discrepancy

Resource `R-SEH-DISCREPANCY`, revision 1.

Triage a verification discrepancy

Scope: unexpected product verification result

Stage: unexpected product verification result

Prerequisites: Locate the unexpected observation.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Keep the discrepancy open and obtain the missing assessment.

Output: Track the disposition and required reverification.

Acceptance: All named checks are supported in this project record.

1. **check-discrepancy_ref** Locate the unexpected observation.

   Applies when: unexpected product verification result

   Input: discrepancy ref

   Complete when: The discrepancy record is identified.

   Linked step or source: discrepancy_ref

2. **check-setup_review** Assess procedure, facilities and conditions before attributing a product fault.

   Applies when: unexpected product verification result

   Input: setup review

   Complete when: The assessment is documented.

   Linked step or source: setup_review

3. **check-disposition** Identify the follow-up action and its owner.

   Applies when: unexpected product verification result

   Input: disposition

   Complete when: A disposition record exists.

   Linked step or source: disposition

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §5.3.1.2.3, Analyze Product Verification Results and Report, pp. 97–98. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
