# Review an ITS requirement for method assignment and parent trace

Resource `R-FHWA-METHOD`, revision 1.

Review an ITS requirement for method assignment and parent trace

Scope: intelligent transportation system requirements

Stage: requirements review

Prerequisites: Identified ITS requirement undergoing review.

Exceptions: Table 5 is FHWA guidance for ITS. A populated field alone does not validate a requirement.

Stop: Keep the review open when a method or trace is missing or disputed.

Output: Field review disposition and any missing field names.

Acceptance: Both fields are documented. Adequacy remains an engineering review decision.

1. **item-method** Identify the verification method assigned to this requirement.

   Applies when: intelligent transportation system requirements

   Input: Requirement record and method assignment

   Complete when: A method is named for the specific requirement.

   Linked step or source: method

2. **item-trace** Read the stakeholder need or parent requirement identifier.

   Applies when: intelligent transportation system requirements

   Input: Requirement trace record

   Complete when: A trace points to a need or parent requirement.

   Linked step or source: trace

indexed_statement: A reviewer can check whether a verification method has been assigned to a requirement.

source_limit: A recorded method alone cannot establish technical verifiability.

Source: FHWA, Systems Engineering for ITS, fourth generation, December 2022, 3.3.6, Table 5, Verifiable. https://ops.fhwa.dot.gov/seits/sections/section3/3_3_6.html
