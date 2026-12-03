# Decompose Components

Resource `R-ESA-AD-DECOMPOSE-COMPONENTS`, revision 1.

Partition the physical model into identified components and describe their responsibilities.

Scope: Historical ESA software architectural design / decompose components

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-parent-component** Identify the parent component in the case record.

   Applies when: Historical ESA software architectural design / decompose components

   Input: parent_component

   Complete when: A named case record or value is supplied.

   Linked step or source: s-parent-component

2. **i-child-components** Identify the child components in the case record.

   Applies when: Historical ESA software architectural design / decompose components

   Input: child_components

   Complete when: A named case record or value is supplied.

   Linked step or source: s-child-components

3. **i-allocated-responsibilities** Identify the allocated responsibilities in the case record.

   Applies when: Historical ESA software architectural design / decompose components

   Input: allocated_responsibilities

   Complete when: A named case record or value is supplied.

   Linked step or source: s-allocated-responsibilities

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.1, Decomposition Of The Software Into Components, printed p. 7. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
