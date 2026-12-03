# Check whether the cited method covers the actual process

Resource `R-SPEC-27-METHOD`, revision 1.

Check whether the cited method covers the actual process

Scope: NIST uncertainty report referring to an external method

Stage: NIST uncertainty report referring to an external method

Prerequisites: Review cited method for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Update the referenced description or correct the report before release.

Output: Retain the linked description with the uncertainty report.

Acceptance: Retain the linked description with the uncertainty report.

1. **item-cited_method** Review cited method for this case.

   Applies when: NIST uncertainty report referring to an external method

   Input: cited method

   Complete when: Record identifies cited method.

   Linked step or source: cited_method

2. **item-process_used** Review process used for this case.

   Applies when: NIST uncertainty report referring to an external method

   Input: process used

   Complete when: Record identifies process used.

   Linked step or source: process_used

3. **item-description_matches_process** Review description matches process for this case.

   Applies when: NIST uncertainty report referring to an external method

   Input: description matches process

   Complete when: description matches process agrees with True.

   Linked step or source: description_matches_process

interpretation: A report that points to a separate description of its uncertainty evaluation requires the reference to remain consistent with the measurement process used.

source_representation_url: https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-7-reporting-uncertainty

Source: NIST, Guidelines for Evaluating and Expressing the Uncertainty of NIST Measurement Results, Technical Note 1297, 1994 edition, 7.2, published descriptions referenced by reports. https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-7-reporting-uncertainty
