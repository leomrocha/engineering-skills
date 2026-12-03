# Service Performance

Resource `R-ESA-AD-SERVICE-PERFORMANCE`, revision 1.

Identify the components participating in a service before allocating its performance demands.

Scope: Historical ESA software architectural design / service performance

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-service-ref** Identify the service ref in the case record.

   Applies when: Historical ESA software architectural design / service performance

   Input: service_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-service-ref

2. **i-participating-components** Identify the participating components in the case record.

   Applies when: Historical ESA software architectural design / service performance

   Input: participating_components

   Complete when: A named case record or value is supplied.

   Linked step or source: s-participating-components

3. **i-performance-demand** Identify the performance demand in the case record.

   Applies when: Historical ESA software architectural design / service performance

   Input: performance_demand

   Complete when: A named case record or value is supplied.

   Linked step or source: s-performance-demand

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.2 / Performance requirements, Performance Requirements, printed p. 8. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
