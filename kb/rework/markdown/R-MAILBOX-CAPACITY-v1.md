# Classify a full mailbox failure in an enhanced status record

Resource `R-MAILBOX-CAPACITY`, revision 1.

Classify a full mailbox failure in an enhanced status record

Scope: mailbox_full_enhanced_status_review

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Recommendation for enhanced mail status X.2.2, limited to this edition.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: All listed checks pass within the stated decision scope.

1. **item-s1** Confirm the cause is recipient mailbox capacity.

   Applies when: mailbox_full_enhanced_status_review

   Input: Recipient failure report.

   Complete when: The failure is a full mailbox, rather than a single oversized message.

   Linked step or source: s1

2. **item-s2** Review the enhanced status classification.

   Applies when: mailbox_full_enhanced_status_review

   Input: Failure classification for X.2.2.

   Complete when: The recommended classification is persistent transient failure.

   Linked step or source: s2

indexed_statement: When the recipient mailbox reaches quota or physical capacity, the recommended classification for X.2.2 is persistent transient failure.

source_limit: Recommendation for enhanced mail status X.2.2, limited to this edition.

Source: IETF, Enhanced Mail System Status Codes, RFC 3463, January 2003, Section 3.3, Mailbox Status, X.2.2, p. 7. https://www.rfc-editor.org/rfc/rfc3463.txt
