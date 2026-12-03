# Repair Conditions

Resource `R-ESA-SR-REPAIR-CONDITIONS`, revision 1.

For a repair-time requirement, identify the state to restore and the conditions and time allowed.

Scope: Historical ESA software requirements definition / repair conditions

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-restored-state** Review the restored state in the case record.

   Applies when: Historical ESA software requirements definition / repair conditions

   Input: restored_state

   Complete when: A named case record or value is supplied.

   Linked step or source: s-restored-state

2. **i-conditions** Review the conditions in the case record.

   Applies when: Historical ESA software requirements definition / repair conditions

   Input: conditions

   Complete when: A named case record or value is supplied.

   Linked step or source: s-conditions

3. **i-time-allowed** Review the time allowed in the case record.

   Applies when: Historical ESA software requirements definition / repair conditions

   Input: time_allowed

   Complete when: A named case record or value is supplied.

   Linked step or source: s-time-allowed

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 2.4.13, Maintainability Requirements, printed p. 16. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
