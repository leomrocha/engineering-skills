# Reliability Context

Resource `R-ESA-SR-RELIABILITY-CONTEXT`, revision 1.

Identify the function, operating conditions and time interval for which a reliability demand is made.

Scope: Historical ESA software requirements definition / reliability context

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-function-ref** Identify the function ref in the case record.

   Applies when: Historical ESA software requirements definition / reliability context

   Input: function_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-function-ref

2. **i-conditions** Identify the conditions in the case record.

   Applies when: Historical ESA software requirements definition / reliability context

   Input: conditions

   Complete when: A named case record or value is supplied.

   Linked step or source: s-conditions

3. **i-time-interval** Identify the time interval in the case record.

   Applies when: Historical ESA software requirements definition / reliability context

   Input: time_interval

   Complete when: A named case record or value is supplied.

   Linked step or source: s-time-interval

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 2.4.12, Reliability Requirements, printed p. 15. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
