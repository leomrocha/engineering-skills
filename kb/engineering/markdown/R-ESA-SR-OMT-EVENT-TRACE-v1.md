# Omt Event Trace

Resource `R-ESA-SR-OMT-EVENT-TRACE`, revision 1.

In the OMT dynamic view, use observed event sequences to define the state transitions and actions of affected objects.

Scope: Historical ESA software requirements definition / omt event trace

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-event-sequence** Identify an example event sequence in the problem domain.

   Applies when: Historical ESA software requirements definition / omt event trace

   Input: event_sequence

   Complete when: A named case record or value is supplied.

   Linked step or source: s-event-sequence

2. **i-objects-affected** Identify objects that receive the events.

   Applies when: Historical ESA software requirements definition / omt event trace

   Input: objects_affected

   Complete when: A named case record or value is supplied.

   Linked step or source: s-objects-affected

3. **i-transition-diagram** Locate the affected state transitions.

   Applies when: Historical ESA software requirements definition / omt event trace

   Input: transition_diagram

   Complete when: A named case record or value is supplied.

   Linked step or source: s-transition-diagram

4. **i-is-trace-consistent** Replay the event sequence against the transitions and actions.

   Applies when: Historical ESA software requirements definition / omt event trace

   Input: is_trace_consistent

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-trace-consistent

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 3.4.2, Omt, printed p. 26. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
