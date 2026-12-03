# Trace an allocated requirement to its source

Resource `R-SEH-REQ-TRACE`, revision 1.

Trace an allocated requirement to its source

Scope: allocated requirement trace review

Stage: allocated requirement trace review

Prerequisites: Identify the baselined source requirement and revision.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Find the baseline or absent trace evidence.

Output: Record the trace for impact review.

Acceptance: All named checks are supported in this project record.

1. **check-parent_revision** Identify the baselined source requirement and revision.

   Applies when: allocated requirement trace review

   Input: parent revision

   Complete when: A pinned parent reference exists.

   Linked step or source: parent_revision

2. **check-child_id** Identify the allocated child.

   Applies when: allocated requirement trace review

   Input: child id

   Complete when: The child has an identifier.

   Linked step or source: child_id

3. **check-reverse_link** Inspect the source-to-child and child-to-source traces.

   Applies when: allocated requirement trace review

   Input: reverse link

   Complete when: Both directions exist.

   Linked step or source: reverse_link

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §6.2.1.2.3, Conduct Expectations and Requirements Traceability, pp. 132–133. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
