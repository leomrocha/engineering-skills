# Feature Prototype

Resource `R-ESA-AD-FEATURE-PROTOTYPE`, revision 1.

Select a partial-system prototype when the open architectural question is the feasibility of a particular design feature.

Scope: Historical ESA software architectural design / feature prototype

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-is-single-feature-question** Identify whether the open issue concerns one feature.

   Applies when: Historical ESA software architectural design / feature prototype

   Input: is_single_feature_question

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-single-feature-question

2. **i-feature-ref** Identify that design feature.

   Applies when: Historical ESA software architectural design / feature prototype

   Input: feature_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-feature-ref

3. **i-feasibility-result** Record the result of the feature feasibility trial.

   Applies when: Historical ESA software architectural design / feature prototype

   Input: feasibility_result

   Complete when: A named case record or value is supplied.

   Linked step or source: s-feasibility-result

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.4, Prototyping, printed p. 24. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
