# Separate system-test planning from per-requirement procedures

Resource `R-ESA-SR-ITEMS-TEST-PLAN-DETAIL`, revision 1.

Separate system-test planning from per-requirement procedures

Scope: Historical SR TEST-PLAN-DETAIL

Stage: Historical SR TEST-PLAN-DETAIL

Prerequisites: Review system test arrangements for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-system_test_arrangements** Review system test arrangements for this case.

   Applies when: Historical SR TEST-PLAN-DETAIL

   Input: system test arrangements

   Complete when: system test arrangements agrees with SR plan.

   Linked step or source: system_test_arrangements

2. **item-individual_test_specifications** Review individual test specifications for this case.

   Applies when: Historical SR TEST-PLAN-DETAIL

   Input: individual test specifications

   Complete when: individual test specifications agrees with DD detail.

   Linked step or source: individual_test_specifications

interpretation: The SR-phase system test plan addresses general arrangements. Specific tests for individual requirements follow during detailed design.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §6.6, PDF p. 58. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
