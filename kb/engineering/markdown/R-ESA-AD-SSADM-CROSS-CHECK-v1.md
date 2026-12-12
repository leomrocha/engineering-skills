# Ssadm Cross Check

Resource `R-ESA-AD-SSADM-CROSS-CHECK`, revision 1.

In SSADM, compare the process and data models built in parallel and investigate discrepancies before accepting the physical design.

Scope: Historical ESA software architectural design / ssadm cross check

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-process-model** Review the process model in the case record.

   Applies when: Historical ESA software architectural design / ssadm cross check

   Input: process_model

   Complete when: A named case record or value is supplied.

   Linked step or source: s-process-model

2. **i-data-model** Review the data model in the case record.

   Applies when: Historical ESA software architectural design / ssadm cross check

   Input: data_model

   Complete when: A named case record or value is supplied.

   Linked step or source: s-data-model

3. **i-is-consistency-review-complete** Review the consistency review complete in the case record.

   Applies when: Historical ESA software architectural design / ssadm cross check

   Input: is_consistency_review_complete

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-consistency-review-complete

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 3.2.3, Ssadm, printed p. 36. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
