# Hidden Decisions

Resource `R-ESA-AD-HIDDEN-DECISIONS`, revision 1.

Identify the design decisions a component keeps internal and review what its external interface exposes.

Scope: Historical ESA software architectural design / hidden decisions

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-component-ref** Identify the component ref in the case record.

   Applies when: Historical ESA software architectural design / hidden decisions

   Input: component_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-component-ref

2. **i-internal-decision** Identify the internal decision in the case record.

   Applies when: Historical ESA software architectural design / hidden decisions

   Input: internal_decision

   Complete when: A named case record or value is supplied.

   Linked step or source: s-internal-decision

3. **i-exposed-interface** Identify the exposed interface in the case record.

   Applies when: Historical ESA software architectural design / hidden decisions

   Input: exposed_interface

   Complete when: A named case record or value is supplied.

   Linked step or source: s-exposed-interface

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.3 / Information hiding, Information Hiding, printed p. 23. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
