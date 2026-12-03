# Avoid reporting an inspection date as a QC date

Resource `R-SPEC-34-QC-DATE`, revision 1.

Avoid reporting an inspection date as a QC date

Scope: NBI inspection event without an independent QC review

Stage: NBI inspection event without an independent QC review

Prerequisites: Review review status for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Remove the substituted date or identify an actual QC review.

Output: Preserve the omission for the event.

Acceptance: Preserve the omission for the event.

1. **item-review_status** Review review status for this case.

   Applies when: NBI inspection event without an independent QC review

   Input: review status

   Complete when: review status agrees with not performed.

   Linked step or source: review_status

2. **item-qc_date_field** Review qc date field for this case.

   Applies when: NBI inspection event without an independent QC review

   Input: qc date field

   Complete when: qc date field agrees with omitted.

   Linked step or source: qc_date_field

interpretation: The item records completion of an independent quality-control review. If no review was performed the date is omitted; the inspection date is not a substitute.

source_representation_url: https://rosap.ntl.bts.gov/view/dot/62664/dot_62664_DS1.pdf

Source: FHWA, Specifications for the National Bridge Inventory, FHWA-HIF-22-017, March 2022, 6.2, B.IE.08 Inspection Quality Control Date, p. 230, Specification and Examples. https://rosap.ntl.bts.gov/view/dot/62664/dot_62664_DS1.pdf
