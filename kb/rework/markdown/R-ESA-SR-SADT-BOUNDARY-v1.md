# Sadt Boundary

Resource `R-ESA-SR-SADT-BOUNDARY`, revision 1.

When using SADT, establish external interfaces in a context diagram before progressively decomposing functions and their data.

Scope: Historical ESA software requirements definition / sadt boundary

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-context-diagram** Locate the diagram defining the boundary.

   Applies when: Historical ESA software requirements definition / sadt boundary

   Input: context_diagram

   Complete when: A named case record or value is supplied.

   Linked step or source: s-context-diagram

2. **i-external-interfaces** Identify exchanges across that boundary.

   Applies when: Historical ESA software requirements definition / sadt boundary

   Input: external_interfaces

   Complete when: A named case record or value is supplied.

   Linked step or source: s-external-interfaces

3. **i-is-decomposition-aligned** Compare decomposition of functions with decomposition of the data they exchange.

   Applies when: Historical ESA software requirements definition / sadt boundary

   Input: is_decomposition_aligned

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-decomposition-aligned

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 3.3.3, Sadt, printed p. 23. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
