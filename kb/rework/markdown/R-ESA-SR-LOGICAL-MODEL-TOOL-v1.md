# Logical Model Tool

Resource `R-ESA-SR-LOGICAL-MODEL-TOOL`, revision 1.

Assess the modelling tool for the selected method before relying on it to construct a logical model.

Scope: Historical ESA software requirements definition / logical model tool

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-method-ref** Review the method ref in the case record.

   Applies when: Historical ESA software requirements definition / logical model tool

   Input: method_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-method-ref

2. **i-tool-version** Review the tool version in the case record.

   Applies when: Historical ESA software requirements definition / logical model tool

   Input: tool_version

   Complete when: A named case record or value is supplied.

   Linked step or source: s-tool-version

3. **i-is-method-supported** Review the method supported in the case record.

   Applies when: Historical ESA software requirements definition / logical model tool

   Input: is_method_supported

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-method-supported

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

capabilities: Assess the modelling tool for the selected method before relying on it to construct a logical model.

limits: Method selection does not authorize execution.

tool_version: Assess the version proposed in the case.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 4.2, Tools For Logical Model Construction, printed p. 37. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
