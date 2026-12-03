# Compare a STEP exchange length using an agreed tolerance (Update 6)

Resource `R-STEP-PROP`, revision 1.

Compare a STEP exchange length using an agreed tolerance (Update 6)

Scope: step_length_exchange_mm_update_6

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Local millimetre-length comparison within this edition. The caller supplies the agreed tolerance; the guide does not set it.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: All listed checks pass within the stated decision scope.

1. **item-s1** Select the corresponding source and receiver properties.

   Applies when: step_length_exchange_mm_update_6

   Input: Length property identifiers, units and exchange record.

   Complete when: Both values are for the same geometric property in the same units.

   Linked step or source: s1

2. **item-s2** Compare the absolute difference with the agreed tolerance.

   Applies when: step_length_exchange_mm_update_6

   Input: Source length, recomputed length and agreed tolerance, in millimetres.

   Complete when: The magnitude of the difference does not exceed the stated tolerance.

   Linked step or source: s2

indexed_statement: An exchange review can compare an exported geometric property with a value recomputed by the receiver against an agreed tolerance.

source_limit: Exchange review records only. The guide describes possible checks and does not require every STEP file to contain validation properties.

Source: NIST, STEP File Analyzer and Viewer User Guide, Update 6, NIST AMS 200-10, June 2020, 6.3 Validation Properties, p. 56. https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=930478
