# Distinguish Churchill station construction, recognition and listing dates

Resource `R-CRHP-6727-CHRONOLOGY`, revision 1.

Catch confusion between building chronology and later heritage register events.

Scope: Canadian Register entry 6727 chronology review

Stage: historic building catalogue review

Prerequisites: Pin register entry 6727 and normalize each date under its source field.

Exceptions: Use separate source records for changes to the building or current condition.

Stop: Seek the original field or resolve competing records before concluding.

Output: Review of source attribution for three events in the station chronology.

Acceptance: All three date fields match the appropriate source events.

1. **check-construction_period** Read the construction period field for Churchill station.

   Applies when: Canadian Register entry 6727 chronology review

   Input: construction_period

   Complete when: The normalized value matches the cited register field.

   Linked step or source: construction_period

2. **check-formal_recognition** Read the formal recognition field for Churchill station.

   Applies when: Canadian Register entry 6727 chronology review

   Input: formal_recognition

   Complete when: The normalized value matches the cited register field.

   Linked step or source: formal_recognition

3. **check-register_listing** Read the register listing field for Churchill station.

   Applies when: Canadian Register entry 6727 chronology review

   Input: register_listing

   Complete when: The normalized value matches the cited register field.

   Linked step or source: register_listing

source_representation_url: https://www.historicplaces.ca/en/rep-reg/place-lieu.aspx?id=6727

Source: Canadian Register of Historic Places (administered by Parks Canada), VIA Rail - Canadian National Railway Station, Churchill, Manitoba, Register entry 6727; listed 2007-02-21; English representation read 2026-12-03, revision date unknown, Construction Date(s); Listed on the Canadian Register; Recognition > Recognition Date; Statement of Significance > Heritage Value. https://www.historicplaces.ca/en/rep-reg/place-lieu.aspx?id=6727
