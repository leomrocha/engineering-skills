# Reassess the configuration plan after a significant context change

Resource `R-SEH-CM-REVIEW`, revision 1.

Reassess the configuration plan after a significant context change

Scope: significant configuration planning context change

Stage: significant configuration planning context change

Prerequisites: Identify the change in configuration management context.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Obtain the affected plan and planning review.

Output: Record the plan review disposition.

Acceptance: All named checks are supported in this project record.

1. **check-context_change** Identify the change in configuration management context.

   Applies when: significant configuration planning context change

   Input: context change

   Complete when: The specific change is recorded.

   Linked step or source: context_change

2. **check-plan_revision** Identify the affected CM plan.

   Applies when: significant configuration planning context change

   Input: plan revision

   Complete when: A plan revision is pinned.

   Linked step or source: plan_revision

3. **check-review_ref** Locate the resulting planning review.

   Applies when: significant configuration planning context change

   Input: review ref

   Complete when: The review or re-evaluation is documented.

   Linked step or source: review_ref

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, Appendix M, CM Plan Outline, p. 239. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
