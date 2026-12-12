# Performance Path

Resource `R-ESA-SR-PERFORMANCE-PATH`, revision 1.

Check compatibility of performance demands along a logical data path and leave implementation allocations to design.

Scope: Historical ESA software requirements definition / performance path

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-data-path** Identify the path and the functions sharing a performance demand.

   Applies when: Historical ESA software requirements definition / performance path

   Input: data_path

   Complete when: A named case record or value is supplied.

   Linked step or source: s-data-path

2. **i-is-demand-compatible** Review the demands together for conflicts.

   Applies when: Historical ESA software requirements definition / performance path

   Input: is_demand_compatible

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-demand-compatible

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 2.3.2, Performance Analysis, printed p. 8. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
