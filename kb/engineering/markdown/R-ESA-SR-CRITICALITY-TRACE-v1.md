# Criticality Trace

Resource `R-ESA-SR-CRITICALITY-TRACE`, revision 1.

When a user capability already has a hazard consequence category, trace that classification to the related requirements.

Scope: Historical ESA software requirements definition / criticality trace

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-capability-category** Identify the assigned capability category.

   Applies when: Historical ESA software requirements definition / criticality trace

   Input: capability_category

   Complete when: A named case record or value is supplied.

   Linked step or source: s-capability-category

2. **i-related-requirements** Trace associated derived requirements.

   Applies when: Historical ESA software requirements definition / criticality trace

   Input: related_requirements

   Complete when: A named case record or value is supplied.

   Linked step or source: s-related-requirements

3. **i-is-classification-propagated** Check that each linked requirement records the assigned classification.

   Applies when: Historical ESA software requirements definition / criticality trace

   Input: is_classification_propagated

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-classification-propagated

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 2.3.3, Criticality Analysis, printed p. 8. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
