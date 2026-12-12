# Component Purpose

Resource `R-ESA-AD-COMPONENT-PURPOSE`, revision 1.

Review whether activities assigned to a component serve one identifiable purpose.

Scope: Historical ESA software architectural design / component purpose

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-component-ref** Identify the component ref in the case record.

   Applies when: Historical ESA software architectural design / component purpose

   Input: component_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-component-ref

2. **i-declared-purpose** Identify the declared purpose in the case record.

   Applies when: Historical ESA software architectural design / component purpose

   Input: declared_purpose

   Complete when: A named case record or value is supplied.

   Linked step or source: s-declared-purpose

3. **i-is-activity-set-cohesive** Confirm the reviewer’s assessment of activity set cohesive.

   Applies when: Historical ESA software architectural design / component purpose

   Input: is_activity_set_cohesive

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-activity-set-cohesive

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.3 / Cohesion, Cohesion, printed p. 16. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
