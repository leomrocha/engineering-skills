# Identify the source of component coupling

Resource `R-ESA-AD-ITEMS-COUPLING-CLASS`, revision 1.

Identify the source of component coupling

Scope: Historical AD COUPLING-CLASS

Stage: Historical AD COUPLING-CLASS

Prerequisites: Review needed values for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-needed_values** Review needed values for this case.

   Applies when: Historical AD COUPLING-CLASS

   Input: needed values

   Complete when: needed values agrees with data.

   Linked step or source: needed_values

2. **item-excess_structure** Review excess structure for this case.

   Applies when: Historical AD COUPLING-CLASS

   Input: excess structure

   Complete when: excess structure agrees with stamp.

   Linked step or source: excess_structure

3. **item-behavior_flags** Review behavior flags for this case.

   Applies when: Historical AD COUPLING-CLASS

   Input: behavior flags

   Complete when: behavior flags agrees with control.

   Linked step or source: behavior_flags

4. **item-shared_storage** Review shared storage for this case.

   Applies when: Historical AD COUPLING-CLASS

   Input: shared storage

   Complete when: shared storage agrees with common.

   Linked step or source: shared_storage

5. **item-internal_representation** Review internal representation for this case.

   Applies when: Historical AD COUPLING-CLASS

   Input: internal representation

   Complete when: internal representation agrees with content.

   Linked step or source: internal_representation

interpretation: The guide distinguishes passing required data, overbroad structures, flags that select behavior, shared storage and direct access to another component’s internal content. Prefer clear boundaries and avoid artificially grouping unrelated data.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §2.3.3.1.2, PDF p. 27. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
