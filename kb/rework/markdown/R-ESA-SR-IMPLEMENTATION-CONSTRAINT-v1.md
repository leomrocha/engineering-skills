# Implementation Constraint

Resource `R-ESA-SR-IMPLEMENTATION-CONSTRAINT`, revision 1.

Historical practices SR15–17 distinguish an imposed implementation constraint from a design choice introduced while describing a function.

Scope: Historical ESA software requirements definition / implementation constraint

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-function-record** Identify the function whose wording specifies implementation.

   Applies when: Historical ESA software requirements definition / implementation constraint

   Input: function_record

   Complete when: A named case record or value is supplied.

   Linked step or source: s-function-record

2. **i-is-constraint-imposed** Check for an actual imposed constraint before retaining implementation detail.

   Applies when: Historical ESA software requirements definition / implementation constraint

   Input: is_constraint_imposed

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-constraint-imposed

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), APPENDIX C, Mandatory Practices, printed p. C-1. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
