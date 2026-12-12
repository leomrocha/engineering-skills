# Duplicate Design

Resource `R-ESA-AD-DUPLICATE-DESIGN`, revision 1.

When two components duplicate a function, assess whether the shared behavior can be factored into a reusable component.

Scope: Historical ESA software architectural design / duplicate design

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-candidate-components** Identify the candidate components in the case record.

   Applies when: Historical ESA software architectural design / duplicate design

   Input: candidate_components

   Complete when: A named case record or value is supplied.

   Linked step or source: s-candidate-components

2. **i-shared-behavior** Identify the shared behavior in the case record.

   Applies when: Historical ESA software architectural design / duplicate design

   Input: shared_behavior

   Complete when: A named case record or value is supplied.

   Linked step or source: s-shared-behavior

3. **i-factoring-review** Identify the factoring review in the case record.

   Applies when: Historical ESA software architectural design / duplicate design

   Input: factoring_review

   Complete when: A named case record or value is supplied.

   Linked step or source: s-factoring-review

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.3 / Factoring, Factoring, printed p. 21. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
