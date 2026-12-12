# Prepare the receiving site for product transition

Resource `R-SEH-TRANSITION`, revision 1.

Prepare the receiving site for product transition

Scope: product transition planning

Stage: product transition planning

Prerequisites: Identify the receiving integration owner or operational user.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Hold transition readiness open pending the missing information.

Output: Present the transition readiness record to the delivery owner.

Acceptance: All named checks are supported in this project record.

1. **check-recipient** Identify the receiving integration owner or operational user.

   Applies when: product transition planning

   Input: recipient

   Complete when: The recipient and delivery purpose are identified.

   Linked step or source: recipient

2. **check-site** Identify the intended receiving site.

   Applies when: product transition planning

   Input: site

   Complete when: A site is named.

   Linked step or source: site

3. **check-ready** Check the site against the handling and use required at this stage.

   Applies when: product transition planning

   Input: ready

   Complete when: The responsible team confirms readiness.

   Linked step or source: ready

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §5.5.1.2.1–5.5.1.2.2, p. 109. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
