# Model Repository

Resource `R-ESA-AD-MODEL-REPOSITORY`, revision 1.

For a design modelling tool, evaluate support for the selected method, a shared model dictionary for consistency checking, and model baseline control.

Scope: Historical ESA software architectural design / model repository

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-is-method-supported** Confirm the tool implements the required part of the design method.

   Applies when: Historical ESA software architectural design / model repository

   Input: is_method_supported

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-method-supported

2. **i-is-repository-integrated** Check repository support for consistency checks.

   Applies when: Historical ESA software architectural design / model repository

   Input: is_repository_integrated

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-repository-integrated

3. **i-baseline-control** Describe how successive model versions are controlled.

   Applies when: Historical ESA software architectural design / model repository

   Input: baseline_control

   Complete when: A named case record or value is supplied.

   Linked step or source: s-baseline-control

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

capabilities: For a design modelling tool, evaluate support for the selected method, a shared model dictionary for consistency checking, and model baseline control.

inputs: Project method and required exchange or repository capabilities.

limits: Selection does not authorize tool execution.

outputs: Documented capability assessment.

tool_version: Unspecified in source; assess the candidate version separately.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 4.2, Tools For Physical Model Construction, printed p. 47. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
