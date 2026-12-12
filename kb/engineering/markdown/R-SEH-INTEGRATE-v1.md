# Screen received products for assembly

Resource `R-SEH-INTEGRATE`, revision 1.

Screen received products for assembly

Scope: received product assembly readiness

Stage: received product assembly readiness

Prerequisites: Identify the received article.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Obtain the missing receipt, validation or environment record.

Output: Present the assembly package to the responsible integrator.

Acceptance: All named checks are supported in this project record.

1. **check-receipt** Identify the received article.

   Applies when: received product assembly readiness

   Input: receipt

   Complete when: Receipt identifies the article.

   Linked step or source: receipt

2. **check-undamaged** Inspect for damage during transition.

   Applies when: received product assembly readiness

   Input: undamaged

   Complete when: No unresolved transit damage is recorded.

   Linked step or source: undamaged

3. **check-validation_ref** Locate validation evidence for the received product.

   Applies when: received product assembly readiness

   Input: validation ref

   Complete when: A validation record is available.

   Linked step or source: validation_ref

4. **check-environment_ready** Review facilities, equipment and workforce readiness.

   Applies when: received product assembly readiness

   Input: environment ready

   Complete when: Readiness is documented.

   Linked step or source: environment_ready

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §5.2.1.2.2–5.2.1.2.5, pp. 87–88. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
