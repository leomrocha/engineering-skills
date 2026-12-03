# Change Control

Resource `R-ESA-SR-CHANGE-CONTROL`, revision 1.

Place approved requirements under formal change control and record approved changes in the document history.

Scope: Historical ESA software requirements definition / change control

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-approved-baseline** Identify the approved baseline.

   Applies when: Historical ESA software requirements definition / change control

   Input: approved_baseline

   Complete when: A named case record or value is supplied.

   Linked step or source: s-approved-baseline

2. **i-change-record** Locate the authorized change.

   Applies when: Historical ESA software requirements definition / change control

   Input: change_record

   Complete when: A named case record or value is supplied.

   Linked step or source: s-change-record

3. **i-is-status-updated** Check the document change and status records reflect it.

   Applies when: Historical ESA software requirements definition / change control

   Input: is_status_updated

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-status-updated

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 5.3, Evolution, printed p. 40. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
