# Classify a destination-system failure independently of a mailbox failure

Resource `R-SPEC-45-DESTINATION`, revision 1.

Classify a destination-system failure independently of a mailbox failure

Scope: enhanced mail status identifying a nonexistent destination system

Stage: enhanced mail status identifying a nonexistent destination system

Prerequisites: Review status detail for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Revisit the classification against the specific detail.

Output: Report the system-level cause separately from mailbox identity.

Acceptance: Report the system-level cause separately from mailbox identity.

1. **item-status_detail** Review status detail for this case.

   Applies when: enhanced mail status identifying a nonexistent destination system

   Input: status detail

   Complete when: status detail agrees with X.1.2.

   Linked step or source: status_detail

2. **item-affected_part** Review affected part for this case.

   Applies when: enhanced mail status identifying a nonexistent destination system

   Input: affected part

   Complete when: affected part agrees with destination system.

   Linked step or source: affected_part

3. **item-class** Review class for this case.

   Applies when: enhanced mail status identifying a nonexistent destination system

   Input: class

   Complete when: class agrees with permanent.

   Linked step or source: class

interpretation: The two permanent address conditions distinguish a nonexistent destination mailbox from a nonexistent or unusable mail system. For Internet addresses the distinction concerns the mailbox and system portions respectively.

source_representation_url: https://www.rfc-editor.org/rfc/rfc3463.txt

Source: IETF, Enhanced Mail System Status Codes, RFC 3463, January 2003, 3.2 Address Status, X.1.1 and X.1.2. https://www.rfc-editor.org/rfc/rfc3463.txt
