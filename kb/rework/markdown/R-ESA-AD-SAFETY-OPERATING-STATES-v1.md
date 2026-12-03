# Safety Operating States

Resource `R-ESA-AD-SAFETY-OPERATING-STATES`, revision 1.

Review the design’s treatment of potential harm in both normal operations and failure conditions.

Scope: Historical ESA software architectural design / safety operating states

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-normal-operation-scenario** Identify the normal operation scenario in the case record.

   Applies when: Historical ESA software architectural design / safety operating states

   Input: normal_operation_scenario

   Complete when: A named case record or value is supplied.

   Linked step or source: s-normal-operation-scenario

2. **i-failure-scenario** Identify the failure scenario in the case record.

   Applies when: Historical ESA software architectural design / safety operating states

   Input: failure_scenario

   Complete when: A named case record or value is supplied.

   Linked step or source: s-failure-scenario

3. **i-design-response** Identify the design response in the case record.

   Applies when: Historical ESA software architectural design / safety operating states

   Input: design_response

   Complete when: A named case record or value is supplied.

   Linked step or source: s-design-response

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.2 / Safety requirements, Safety Requirements, printed p. 14. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
