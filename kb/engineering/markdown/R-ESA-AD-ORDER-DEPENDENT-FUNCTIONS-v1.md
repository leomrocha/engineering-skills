# Order Dependent Functions

Resource `R-ESA-AD-ORDER-DEPENDENT-FUNCTIONS`, revision 1.

For the manual’s simple functional scheduling example, identify direct and indirect data dependencies before proposing independent execution.

Scope: Historical ESA software architectural design / order dependent functions

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-logical-model** Identify the design’s logical function model.

   Applies when: Historical ESA software architectural design / order dependent functions

   Input: logical_model

   Complete when: A named case record or value is supplied.

   Linked step or source: s-logical-model

2. **i-is-independent** Review the proposed independent functions for direct or indirect exchanges.

   Applies when: Historical ESA software architectural design / order dependent functions

   Input: is_independent

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-independent

3. **i-schedule-record** Locate the proposed scheduling relationship.

   Applies when: Historical ESA software architectural design / order dependent functions

   Input: schedule_record

   Complete when: A named case record or value is supplied.

   Linked step or source: s-schedule-record

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.4.3 / Sequential and parallel control flow, Sequential And Parallel Control Flow, printed p. 28. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
