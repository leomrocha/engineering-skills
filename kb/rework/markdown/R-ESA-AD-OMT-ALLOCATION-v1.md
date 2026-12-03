# Omt Allocation

Resource `R-ESA-AD-OMT-ALLOCATION`, revision 1.

In OMT system design, identify potential concurrency before assigning subsystems to processors and specifying how shared resources will be accessed.

Scope: Historical ESA software architectural design / omt allocation

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-subsystems** Identify relevant subsystems.

   Applies when: Historical ESA software architectural design / omt allocation

   Input: subsystems

   Complete when: A named case record or value is supplied.

   Linked step or source: s-subsystems

2. **i-concurrency-ref** Identify activities that can proceed concurrently.

   Applies when: Historical ESA software architectural design / omt allocation

   Input: concurrency_ref

   Complete when: A named case record or value is supplied.

   Linked step or source: s-concurrency-ref

3. **i-processor-allocation** Locate the mapping of subsystems to processors.

   Applies when: Historical ESA software architectural design / omt allocation

   Input: processor_allocation

   Complete when: A named case record or value is supplied.

   Linked step or source: s-processor-allocation

4. **i-access-strategy** Record controls for shared resources.

   Applies when: Historical ESA software architectural design / omt allocation

   Input: access_strategy

   Complete when: A named case record or value is supplied.

   Linked step or source: s-access-strategy

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 3.3.4, Omt, printed p. 41. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
