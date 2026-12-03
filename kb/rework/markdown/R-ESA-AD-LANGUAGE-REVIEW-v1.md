# Language Review

Resource `R-ESA-AD-LANGUAGE-REVIEW`, revision 1.

Review the initial language choice alongside the design method, then revisit compatibility once the architecture has been defined.

Scope: Historical ESA software architectural design / language review

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-method-ref** Identify the architectural design method.

   Applies when: Historical ESA software architectural design / language review

   Input: method_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-method-ref

2. **i-language-ref** Identify the initial language choice.

   Applies when: Historical ESA software architectural design / language review

   Input: language_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-language-ref

3. **i-is-compatible** Review whether the language supports the chosen approach.

   Applies when: Historical ESA software architectural design / language review

   Input: is_compatible

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-compatible

4. **i-review-at-completion** Locate the completed-design review of that choice.

   Applies when: Historical ESA software architectural design / language review

   Input: review_at_completion

   Complete when: A named case record or value is supplied.

   Linked step or source: s-review-at-completion

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.4.5, Selection Of The Programming Language, printed p. 29. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
