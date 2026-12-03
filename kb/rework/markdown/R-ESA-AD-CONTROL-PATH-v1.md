# Control Path

Resource `R-ESA-AD-CONTROL-PATH`, revision 1.

Describe control from initialization through termination and identify which mechanism carries control between components.

Scope: Historical ESA software architectural design / control path

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-initial-state** Identify how execution begins.

   Applies when: Historical ESA software architectural design / control path

   Input: initial_state

   Complete when: A named case record or value is supplied.

   Linked step or source: s-initial-state

2. **i-control-exchange** Identify the pertinent call, message or other control transfer.

   Applies when: Historical ESA software architectural design / control path

   Input: control_exchange

   Complete when: A named case record or value is supplied.

   Linked step or source: s-control-exchange

3. **i-terminal-state** Identify how execution ends.

   Applies when: Historical ESA software architectural design / control path

   Input: terminal_state

   Complete when: A named case record or value is supplied.

   Linked step or source: s-terminal-state

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.4.3, Definition Of Control Flow, printed p. 27. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
