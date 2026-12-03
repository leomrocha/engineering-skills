# Review omission of unknown synchronization accuracy

Resource `R-SPEC-44-CLOCK`, revision 1.

Review omission of unknown synchronization accuracy

Scope: synchronized syslog origin without knowledge of external clock reliability

Stage: synchronized syslog origin without knowledge of external clock reliability

Prerequisites: Review isSynced for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Remove the unsupported accuracy assertion or supply its basis.

Output: Preserve the omission; report the source’s declared synchronization separately.

Acceptance: Preserve the omission; report the source’s declared synchronization separately.

1. **item-isSynced** Review isSynced for this case.

   Applies when: synchronized syslog origin without knowledge of external clock reliability

   Input: isSynced

   Complete when: isSynced agrees with 1.

   Linked step or source: isSynced

2. **item-external_reliability** Review external reliability for this case.

   Applies when: synchronized syslog origin without knowledge of external clock reliability

   Input: external reliability

   Complete when: external reliability agrees with unknown.

   Linked step or source: external_reliability

3. **item-accuracy_field** Review accuracy field for this case.

   Applies when: synchronized syslog origin without knowledge of external clock reliability

   Input: accuracy field

   Complete when: accuracy field agrees with omitted.

   Linked step or source: accuracy_field

interpretation: A synchronized source reports syncAccuracy only when it actually knows the reliability of the external time source. Omitting the field can therefore be appropriate.

source_representation_url: https://www.rfc-editor.org/rfc/rfc5424.txt

Source: IETF, The Syslog Protocol, RFC 5424, March 2009, 7.1.3 syncAccuracy, p. 21. https://www.rfc-editor.org/rfc/rfc5424.txt
