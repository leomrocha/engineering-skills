# Terminology Consistency

Resource `R-ESA-SR-TERMINOLOGY-CONSISTENCY`, revision 1.

Review terms used for different meanings and alternative names used for a single thing when checking a requirements specification for inconsistencies.

Scope: Historical ESA software requirements definition / terminology consistency

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-term-inventory** Locate terms and meanings used in the specification.

   Applies when: Historical ESA software requirements definition / terminology consistency

   Input: term_inventory

   Complete when: A named case record or value is supplied.

   Linked step or source: s-term-inventory

2. **i-is-meaning-consistent** Check for incompatible meanings.

   Applies when: Historical ESA software requirements definition / terminology consistency

   Input: is_meaning_consistent

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-meaning-consistent

3. **i-is-naming-consistent** Review alternative names where they could obscure identity.

   Applies when: Historical ESA software requirements definition / terminology consistency

   Input: is_naming_consistent

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-naming-consistent

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), 5.2.2, Consistency, printed p. 40. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
