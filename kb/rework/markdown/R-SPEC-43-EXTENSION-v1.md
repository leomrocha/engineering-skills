# Preserve the interpretation of recognized HTTP problem details

Resource `R-SPEC-43-EXTENSION`, revision 1.

Preserve the interpretation of recognized HTTP problem details

Scope: benign review of an unfamiliar extension in a problem report

Stage: benign review of an unfamiliar extension in a problem report

Prerequisites: Review known problem field for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Remove unsupported semantics assigned to the unknown extension.

Output: Use the recognized fields for the support report.

Acceptance: Use the recognized fields for the support report.

1. **item-known_problem_field** Review known problem field for this case.

   Applies when: benign review of an unfamiliar extension in a problem report

   Input: known problem field

   Complete when: Record identifies known problem field.

   Linked step or source: known_problem_field

2. **item-unrecognized_extension** Review unrecognized extension for this case.

   Applies when: benign review of an unfamiliar extension in a problem report

   Input: unrecognized extension

   Complete when: Record identifies unrecognized extension.

   Linked step or source: unrecognized_extension

3. **item-unrecognized_field_policy** Review unrecognized field policy for this case.

   Applies when: benign review of an unfamiliar extension in a problem report

   Input: unrecognized field policy

   Complete when: unrecognized field policy agrees with ignore for interpretation.

   Linked step or source: unrecognized_field_policy

interpretation: A consumer ignores unrecognized problem extension members; the standard problem details can still be interpreted.

source_representation_url: https://www.rfc-editor.org/rfc/rfc9457.txt

Source: IETF, Problem Details for HTTP APIs, RFC 9457, July 2023, 3.2, Extension Members. https://www.rfc-editor.org/rfc/rfc9457.txt
