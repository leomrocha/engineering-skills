# Component Coupling

Resource `R-ESA-AD-COMPONENT-COUPLING`, revision 1.

Identify information passed between a pair of components before judging their coupling.

Scope: Historical ESA software architectural design / component coupling

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-component-pair** Identify the component pair in the case record.

   Applies when: Historical ESA software architectural design / component coupling

   Input: component_pair

   Complete when: A named case record or value is supplied.

   Linked step or source: s-component-pair

2. **i-information-exchanged** Identify the information exchanged in the case record.

   Applies when: Historical ESA software architectural design / component coupling

   Input: information_exchanged

   Complete when: A named case record or value is supplied.

   Linked step or source: s-information-exchanged

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.3 / Coupling, Coupling, printed p. 18. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
