# Distinguish service use and internal access

Resource `R-ESA-AD-ITEMS-OODLE-RELATION`, revision 1.

Distinguish service use and internal access

Scope: Historical AD OODLE-RELATION

Stage: Historical AD OODLE-RELATION

Prerequisites: Review published interface for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-published_interface** Review published interface for this case.

   Applies when: Historical AD OODLE-RELATION

   Input: published interface

   Complete when: published interface agrees with client-server.

   Linked step or source: published_interface

2. **item-internal_access** Review internal access for this case.

   Applies when: Historical AD OODLE-RELATION

   Input: internal access

   Complete when: internal access agrees with friendship.

   Linked step or source: internal_access

interpretation: The OODLE dependency diagram separates an invocation of a published class service from a friendship dependency on internal class data. Record which dependency a maintenance change could affect.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §3.3.5, PDF p. 51. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
