# System Prototype

Resource `R-ESA-AD-SYSTEM-PROTOTYPE`, revision 1.

Select a whole-system prototype when the question concerns interactions across the design, for example competition for a shared resource.

Scope: Historical ESA software architectural design / system prototype

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-is-system-interaction-question** Confirm the open question concerns the complete design.

   Applies when: Historical ESA software architectural design / system prototype

   Input: is_system_interaction_question

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-system-interaction-question

2. **i-interaction-ref** Identify the interaction to exercise.

   Applies when: Historical ESA software architectural design / system prototype

   Input: interaction_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-interaction-ref

3. **i-test-result** Locate the behavioral observation from that exercise.

   Applies when: Historical ESA software architectural design / system prototype

   Input: test_result

   Complete when: A named case record or value is supplied.

   Linked step or source: s-test-result

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.4, Prototyping, printed p. 24. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
