# Replay the RFC example for the widget base path

Resource `R-SPEC-43-URI`, revision 1.

Replay the RFC example for the widget base path

Scope: published RFC relative-instance URI example

Stage: published RFC relative-instance URI example

Prerequisites: Review base uri for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck resolution against the actual document base before merging occurrences.

Output: Keep the resolved occurrence identifier for this base.

Acceptance: Keep the resolved occurrence identifier for this base.

1. **item-base_uri** Review base uri for this case.

   Applies when: published RFC relative-instance URI example

   Input: base uri

   Complete when: base uri agrees with https://api.example.org/widget/456.

   Linked step or source: base_uri

2. **item-instance_reference** Review instance reference for this case.

   Applies when: published RFC relative-instance URI example

   Input: instance reference

   Complete when: instance reference agrees with example-instance.

   Linked step or source: instance_reference

3. **item-resolved_uri** Review resolved uri for this case.

   Applies when: published RFC relative-instance URI example

   Input: resolved uri

   Complete when: resolved uri agrees with https://api.example.org/widget/example-instance.

   Linked step or source: resolved_uri

interpretation: A relative instance identifier is resolved against the document base. A matching relative string returned from two paths can represent distinct occurrences.

source_representation_url: https://www.rfc-editor.org/rfc/rfc9457.txt

Source: IETF, Problem Details for HTTP APIs, RFC 9457, July 2023, 3.1.5, instance, relative URI example. https://www.rfc-editor.org/rfc/rfc9457.txt
