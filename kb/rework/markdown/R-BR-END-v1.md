# Review the completion date for a single-day inspection

Resource `R-BR-END`, revision 1.

Review the completion date for a single-day inspection

Scope: snbi_single_day_inspection

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Inspection event reported under this edition. Date checks do not assess bridge condition.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: All listed checks pass within the stated decision scope.

1. **item-s1** Identify the inspection type and first field day.

   Applies when: snbi_single_day_inspection

   Input: Completed field inspection record.

   Complete when: The first field day belongs to this inspection type.

   Linked step or source: s1

2. **item-s2** Check that the final field day matches the start for a single-day inspection.

   Applies when: snbi_single_day_inspection

   Input: Recorded YYYYMMDD start and completion dates.

   Complete when: The recorded dates match and use the requested eight-digit format.

   Linked step or source: s2

indexed_statement: Report the field completion date for the inspection type in YYYYMMDD format; on a single-day inspection it equals the start date.

source_limit: Inspection event reported under this edition. Date checks do not assess bridge condition.

Source: FHWA, Specifications for the National Bridge Inventory, FHWA-HIF-22-017, March 2022, 6.2, B.IE.03, p. 225. https://rosap.ntl.bts.gov/view/dot/62664/dot_62664_DS1.pdf
