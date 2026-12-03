# Keep reported time provenance separate from the timestamp string

Resource `R-SPEC-44-ZONE`, revision 1.

Keep reported time provenance separate from the timestamp string

Scope: published syslog example without known zone or synchronization

Stage: published syslog example without known zone or synchronization

Prerequisites: Review tzKnown for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Remove the unsupported local-time-zone assertion.

Output: Retain the uncertainty in the incident timeline.

Acceptance: Retain the uncertainty in the incident timeline.

1. **item-tzKnown** Review tzKnown for this case.

   Applies when: published syslog example without known zone or synchronization

   Input: tzKnown

   Complete when: tzKnown agrees with 0.

   Linked step or source: tzKnown

2. **item-isSynced** Review isSynced for this case.

   Applies when: published syslog example without known zone or synchronization

   Input: isSynced

   Complete when: isSynced agrees with 0.

   Linked step or source: isSynced

3. **item-zone_conclusion** Review zone conclusion for this case.

   Applies when: published syslog example without known zone or synchronization

   Input: zone conclusion

   Complete when: zone conclusion agrees with unknown.

   Linked step or source: zone_conclusion

interpretation: The first timeQuality example explicitly signals lack of knowledge about the time zone and synchronization. A timestamp alone cannot supply that missing provenance.

source_representation_url: https://www.rfc-editor.org/rfc/rfc5424.txt

Source: IETF, The Syslog Protocol, RFC 5424, March 2009, 7.1.4 Examples, first example, p. 21. https://www.rfc-editor.org/rfc/rfc5424.txt
