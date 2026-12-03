# Replacement Model

Resource `R-ESA-SR-REPLACEMENT-MODEL`, revision 1.

For a replacement system using DeMarco/SSADM, distinguish the present physical solution from its essential behavior, then use documented user changes to construct the required logical model.

Scope: Historical ESA software requirements definition / replacement model

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-is-replacement** Confirm an existing system is being replaced.

   Applies when: Historical ESA software requirements definition / replacement model

   Input: is_replacement

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-replacement

2. **i-current-implementation** Identify the current physical model.

   Applies when: Historical ESA software requirements definition / replacement model

   Input: current_implementation

   Complete when: A named case record or value is supplied.

   Linked step or source: s-current-implementation

3. **i-current-logical** Extract its essential behavior.

   Applies when: Historical ESA software requirements definition / replacement model

   Input: current_logical

   Complete when: A named case record or value is supplied.

   Linked step or source: s-current-logical

4. **i-requested-changes** Identify the problems and changes in the user record.

   Applies when: Historical ESA software requirements definition / replacement model

   Input: requested_changes

   Complete when: A named case record or value is supplied.

   Linked step or source: s-requested-changes

5. **i-required-logical** Locate the required logical model for the new system.

   Applies when: Historical ESA software requirements definition / replacement model

   Input: required_logical

   Complete when: A named case record or value is supplied.

   Linked step or source: s-required-logical

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 3.3.1, Demarco/Ssadm, printed p. 22. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
