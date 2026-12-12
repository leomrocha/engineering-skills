# Replay the stated clock-offset bound in seconds

Resource `R-SPEC-44-SECONDS`, revision 1.

Replay the stated clock-offset bound in seconds

Scope: RFC 5424 published timeQuality example

Stage: RFC 5424 published timeQuality example

Prerequisites: Review accuracy us for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Check the source units and distinguish maximum offset from observed error.

Output: Report the example as a bound on offset.

Acceptance: Report the example as a bound on offset.

1. **item-accuracy_us** Review accuracy us for this case.

   Applies when: RFC 5424 published timeQuality example

   Input: accuracy us

   Complete when: accuracy us agrees with 60000000.

   Linked step or source: accuracy_us

2. **item-offset_bound** Review offset bound for this case.

   Applies when: RFC 5424 published timeQuality example

   Input: offset bound

   Complete when: offset bound agrees with 60.

   Linked step or source: offset_bound

interpretation: In the last example a synchronization accuracy of 60,000,000 microseconds corresponds to a maximum offset of 60 seconds. It is a bound, not a measured clock error.

source_representation_url: https://www.rfc-editor.org/rfc/rfc5424.txt

Source: IETF, The Syslog Protocol, RFC 5424, March 2009, 7.1.4, Examples, p. 22, final timeQuality example. https://www.rfc-editor.org/rfc/rfc5424.txt
