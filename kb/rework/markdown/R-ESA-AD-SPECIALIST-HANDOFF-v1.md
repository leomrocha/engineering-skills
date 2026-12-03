# Specialist Handoff

Resource `R-ESA-AD-SPECIALIST-HANDOFF`, revision 1.

Where the developer missed the requirements review and a particular specification method was used, assign staff familiar with that method to examine the requirements.

Scope: Historical ESA software architectural design / specialist handoff

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-specification-method** Identify the method used in the predecessor document.

   Applies when: Historical ESA software architectural design / specialist handoff

   Input: specification_method

   Complete when: A named case record or value is supplied.

   Linked step or source: s-specification-method

2. **i-is-reviewer-familiar** Confirm reviewer familiarity with that method.

   Applies when: Historical ESA software architectural design / specialist handoff

   Input: is_reviewer_familiar

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-reviewer-familiar

3. **i-is-srd-understood** Confirm the receiving team can interpret the requirements.

   Applies when: Historical ESA software architectural design / specialist handoff

   Input: is_srd_understood

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-srd-understood

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.2, Examination Of The Srd, printed p. 4. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
