# Critical Function

Resource `R-ESA-SR-CRITICAL-FUNCTION`, revision 1.

Identify a function whose failure could cause harm and link the safety requirement to that consequence.

Scope: Historical ESA software requirements definition / critical function

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-function-ref** Identify the function ref in the case record.

   Applies when: Historical ESA software requirements definition / critical function

   Input: function_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-function-ref

2. **i-failure-consequence** Identify the failure consequence in the case record.

   Applies when: Historical ESA software requirements definition / critical function

   Input: failure_consequence

   Complete when: A named case record or value is supplied.

   Linked step or source: s-failure-consequence

3. **i-safety-requirement** Identify the safety requirement in the case record.

   Applies when: Historical ESA software requirements definition / critical function

   Input: safety_requirement

   Complete when: A named case record or value is supplied.

   Linked step or source: s-safety-requirement

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 2.4.14, Safety Requirements, printed p. 17. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
