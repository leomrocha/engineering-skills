# Review readiness for planned verification

Resource `R-SEH-VERIFY-READY`, revision 1.

Review readiness for planned verification

Scope: product verification preparation

Stage: product verification preparation

Prerequisites: Identify the article to be verified.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Hold until readiness evidence is available.

Output: Refer the package to the authorized verification lead.

Acceptance: All named checks are supported in this project record.

1. **check-article** Identify the article to be verified.

   Applies when: product verification preparation

   Input: article

   Complete when: The planned article is named.

   Linked step or source: article

2. **check-plan_ref** Locate the verification plan and its requirements.

   Applies when: product verification preparation

   Input: plan ref

   Complete when: The plan references the specified requirements.

   Linked step or source: plan_ref

3. **check-available** Confirm required enabling resources are ready.

   Applies when: product verification preparation

   Input: available

   Complete when: Readiness is documented.

   Linked step or source: available

4. **check-procedure_approved** Check the status of the detailed procedure.

   Applies when: product verification preparation

   Input: procedure approved

   Complete when: The procedure has recorded approval.

   Linked step or source: procedure_approved

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §5.3.1.2.1, Product Verification Preparation, pp. 92–93. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
