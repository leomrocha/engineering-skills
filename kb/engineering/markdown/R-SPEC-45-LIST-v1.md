# Preserve the failure class separately from list-expansion detail

Resource `R-SPEC-45-LIST`, revision 1.

Preserve the failure class separately from list-expansion detail

Scope: mailing list expansion diagnostic

Stage: mailing list expansion diagnostic

Prerequisites: Review enhanced detail for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Do not infer permanence or transience from the detail alone.

Output: Preserve the observed class with the expansion diagnostic.

Acceptance: Preserve the observed class with the expansion diagnostic.

1. **item-enhanced_detail** Review enhanced detail for this case.

   Applies when: mailing list expansion diagnostic

   Input: enhanced detail

   Complete when: enhanced detail agrees with X.2.4.

   Linked step or source: enhanced_detail

2. **item-observed_class** Review observed class for this case.

   Applies when: mailing list expansion diagnostic

   Input: observed class

   Complete when: Record identifies observed class.

   Linked step or source: observed_class

3. **item-class_from_actual_report** Review class from actual report for this case.

   Applies when: mailing list expansion diagnostic

   Input: class from actual report

   Complete when: class from actual report agrees with True.

   Linked step or source: class_from_actual_report

interpretation: A mailing-list expansion problem uses detail X.2.4; it can be temporary or permanent. The detail alone is insufficient to determine the failure class.

source_representation_url: https://www.rfc-editor.org/rfc/rfc3463.txt

Source: IETF, Enhanced Mail System Status Codes, RFC 3463, January 2003, 3.3, Mailbox Status, X.2.4, p. 8. https://www.rfc-editor.org/rfc/rfc3463.txt
