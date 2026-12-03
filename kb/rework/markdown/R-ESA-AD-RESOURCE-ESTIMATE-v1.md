# Resource Estimate

Resource `R-ESA-AD-RESOURCE-ESTIMATE`, revision 1.

Estimate computing resources for development and operation and review them against limits in the requirements.

Scope: Historical ESA software architectural design / resource estimate

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-development-estimate** Locate the development resource estimate.

   Applies when: Historical ESA software architectural design / resource estimate

   Input: development_estimate

   Complete when: A named case record or value is supplied.

   Linked step or source: s-development-estimate

2. **i-operations-estimate** Locate the operational estimate.

   Applies when: Historical ESA software architectural design / resource estimate

   Input: operations_estimate

   Complete when: A named case record or value is supplied.

   Linked step or source: s-operations-estimate

3. **i-is-within-specified-limits** Compare the estimates with the applicable requirements.

   Applies when: Historical ESA software architectural design / resource estimate

   Input: is_within_specified_limits

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-within-specified-limits

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.4.4, Definition Of The Computer Resource Utilisation, printed p. 29. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
