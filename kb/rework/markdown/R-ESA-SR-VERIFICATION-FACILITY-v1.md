# Verification Facility

Resource `R-ESA-SR-VERIFICATION-FACILITY`, revision 1.

If the operational environment is unavailable before delivery, consider which behavior a simulator must reproduce for verification.

Scope: Historical ESA software requirements definition / verification facility

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-is-operational-environment-unavailable** Confirm the case actually lacks the operational environment before delivery.

   Applies when: Historical ESA software requirements definition / verification facility

   Input: is_operational_environment_unavailable

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-operational-environment-unavailable

2. **i-represented-behavior** Identify which operating behavior is to be represented.

   Applies when: Historical ESA software requirements definition / verification facility

   Input: represented_behavior

   Complete when: A named case record or value is supplied.

   Linked step or source: s-represented-behavior

3. **i-verification-requirement** Link the planned verification to the requirement.

   Applies when: Historical ESA software requirements definition / verification facility

   Input: verification_requirement

   Complete when: A named case record or value is supplied.

   Linked step or source: s-verification-requirement

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 2.4.6, Verification Requirements, printed p. 13. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
