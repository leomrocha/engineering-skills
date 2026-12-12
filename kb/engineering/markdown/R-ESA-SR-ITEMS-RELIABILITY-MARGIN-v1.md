# Record assumptions in a derived reliability target

Resource `R-ESA-SR-ITEMS-RELIABILITY-MARGIN`, revision 1.

Record assumptions in a derived reliability target

Scope: Historical SR RELIABILITY-MARGIN

Stage: Historical SR RELIABILITY-MARGIN

Prerequisites: Review margin for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-margin** Review margin for this case.

   Applies when: Historical SR RELIABILITY-MARGIN

   Input: margin

   Complete when: margin agrees with justify for the case.

   Linked step or source: margin

2. **item-failure_classes** Review failure classes for this case.

   Applies when: Historical SR RELIABILITY-MARGIN

   Input: failure classes

   Complete when: failure classes agrees with state severity basis.

   Linked step or source: failure_classes

3. **item-universal_margin** Review universal margin for this case.

   Applies when: Historical SR RELIABILITY-MARGIN

   Input: universal margin

   Complete when: universal margin agrees with not specified.

   Linked step or source: universal_margin

interpretation: When deriving a reliability requirement from availability, provide an appropriate margin and classify failures by severity. The guide supplies no general numerical margin.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.12, PDF p. 21. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
