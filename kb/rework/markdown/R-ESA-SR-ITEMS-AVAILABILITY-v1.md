# Calculate availability from the stated means

Resource `R-ESA-SR-ITEMS-AVAILABILITY`, revision 1.

Calculate availability from the stated means

Scope: Historical SR AVAILABILITY

Stage: Historical SR AVAILABILITY

Prerequisites: Review formula basis for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-formula_basis** Review formula basis for this case.

   Applies when: Historical SR AVAILABILITY

   Input: formula basis

   Complete when: formula basis agrees with stated prose.

   Linked step or source: formula_basis

interpretation: In the guide’s availability relation the numerator is mean available time and the denominator is that time plus mean repair time. Use matching time units and a positive total duration. The fixture uses invented means, not measured reliability.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.12, reliability requirements, availability relation, PDF p. 21. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
