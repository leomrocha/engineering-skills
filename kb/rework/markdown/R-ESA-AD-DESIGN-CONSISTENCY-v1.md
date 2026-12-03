# Design Consistency

Resource `R-ESA-AD-DESIGN-CONSISTENCY`, revision 1.

Review the design for scheduling contradictions and for incompatible meanings assigned to a single term.

Scope: Historical ESA software architectural design / design consistency

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-activity-schedule** Identify the activity schedule in the case record.

   Applies when: Historical ESA software architectural design / design consistency

   Input: activity_schedule

   Complete when: A named case record or value is supplied.

   Linked step or source: s-activity-schedule

2. **i-terminology-record** Identify the terminology record in the case record.

   Applies when: Historical ESA software architectural design / design consistency

   Input: terminology_record

   Complete when: A named case record or value is supplied.

   Linked step or source: s-terminology-record

3. **i-is-consistent** Confirm the reviewer’s assessment of consistent.

   Applies when: Historical ESA software architectural design / design consistency

   Input: is_consistent

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-consistent

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 5.2.2, Consistency, printed p. 50. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
