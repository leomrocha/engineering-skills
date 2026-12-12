# Verify an approved change was incorporated

Resource `R-SEH-CM-IMPLEMENT`, revision 1.

Verify an approved change was incorporated

Scope: approved configuration change follow-up

Stage: approved configuration change follow-up

Prerequisites: Identify the approved change and disposition.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Obtain the approved change, configuration or verification evidence.

Output: Record the verification disposition with the configuration.

Acceptance: All named checks are supported in this project record.

1. **check-approval** Identify the approved change and disposition.

   Applies when: approved configuration change follow-up

   Input: approval

   Complete when: An authorization record exists.

   Linked step or source: approval

2. **check-affected** Locate the configuration and applicable revision.

   Applies when: approved configuration change follow-up

   Input: affected

   Complete when: A configuration record exists.

   Linked step or source: affected

3. **check-verified** Check incorporation against the approved change.

   Applies when: approved configuration change follow-up

   Input: verified

   Complete when: An independent check or verification record confirms incorporation.

   Linked step or source: verified

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §6.5.1.2.3, Manage Configuration Change Control, pp. 148–149. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
