# Baseline Change

Resource `R-ESA-AD-BASELINE-CHANGE`, revision 1.

At detailed-design entry, put the architecture under change control and record approved component changes in its status and change records.

Scope: Historical ESA software architectural design / baseline change

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-design-baseline** Identify the controlled architectural design.

   Applies when: Historical ESA software architectural design / baseline change

   Input: design_baseline

   Complete when: A named case record or value is supplied.

   Linked step or source: s-design-baseline

2. **i-approved-change** Identify the authorized change.

   Applies when: Historical ESA software architectural design / baseline change

   Input: approved_change

   Complete when: A named case record or value is supplied.

   Linked step or source: s-approved-change

3. **i-is-status-updated** Check that the design status and change records reflect it.

   Applies when: Historical ESA software architectural design / baseline change

   Input: is_status_updated

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-status-updated

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 5.3, Evolution, printed p. 50. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
