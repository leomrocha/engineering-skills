# Design Review

Resource `R-ESA-AD-DESIGN-REVIEW`, revision 1.

Review the architectural design and integration plan before handoff to detailed design.

Scope: Historical ESA software architectural design / design review

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-design-document** Identify the candidate architecture.

   Applies when: Historical ESA software architectural design / design review

   Input: design_document

   Complete when: A named case record or value is supplied.

   Linked step or source: s-design-document

2. **i-integration-plan** Identify the proposed integration test plan.

   Applies when: Historical ESA software architectural design / design review

   Input: integration_plan

   Complete when: A named case record or value is supplied.

   Linked step or source: s-integration-plan

3. **i-is-detail-sufficient** Review whether the design permits detailed design to begin.

   Applies when: Historical ESA software architectural design / design review

   Input: is_detail_sufficient

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-detail-sufficient

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.7, The Architectural Design Phase Review, printed p. 31. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
