# Identify an unsupported conformance claim in U7

Resource `R-SPEC-32-LIMIT-U7`, revision 1.

Identify an unsupported conformance claim in U7

Scope: U7 STEP report offered for full schema validation

Stage: U7 STEP report offered for full schema validation

Prerequisites: Review file revision for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Remove the full-schema claim until the relevant validation is available.

Output: Report the basic scope separately from other schema validation.

Acceptance: Report the basic scope separately from other schema validation.

1. **item-file_revision** Review file revision for this case.

   Applies when: U7 STEP report offered for full schema validation

   Input: file revision

   Complete when: Record identifies file revision.

   Linked step or source: file_revision

2. **item-scope_claim** Review scope claim for this case.

   Applies when: U7 STEP report offered for full schema validation

   Input: scope claim

   Complete when: scope claim agrees with basic syntax checked.

   Linked step or source: scope_claim

3. **item-additional_checks_separately_identified** Review additional checks separately identified for this case.

   Applies when: U7 STEP report offered for full schema validation

   Input: additional checks separately identified

   Complete when: additional checks separately identified agrees with True.

   Linked step or source: additional_checks_separately_identified

interpretation: This basic syntax diagnostic omits other schema validation rules; an empty diagnostic cannot support a claim of complete validation.

source_representation_url: https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=933550

Source: NIST, STEP File Analyzer and Viewer User Guide, Update 7, NIST AMS 200-12, October 2021, 7 Syntax Checker, p. 70, exclusions from syntax checks. https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=933550
