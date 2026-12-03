# Duplicate Trace

Resource `R-ESA-SR-DUPLICATE-TRACE`, revision 1.

Where requirements overlap, add a cross-reference so an editor can identify other affected requirements during a change.

Scope: Historical ESA software requirements definition / duplicate trace

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-original-id** Identify the original id in the case record.

   Applies when: Historical ESA software requirements definition / duplicate trace

   Input: original_id

   Complete when: A named case record or value is supplied.

   Linked step or source: s-original-id

2. **i-overlapping-id** Identify the overlapping id in the case record.

   Applies when: Historical ESA software requirements definition / duplicate trace

   Input: overlapping_id

   Complete when: A named case record or value is supplied.

   Linked step or source: s-overlapping-id

3. **i-is-cross-reference-present** Confirm the reviewer’s assessment of cross reference present.

   Applies when: Historical ESA software requirements definition / duplicate trace

   Input: is_cross_reference_present

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-cross-reference-present

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 5.2.3, Modifiability, printed p. 40. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
