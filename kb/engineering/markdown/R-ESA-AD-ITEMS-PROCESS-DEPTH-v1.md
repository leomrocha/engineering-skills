# Separate environmental resources and processing detail

Resource `R-ESA-AD-ITEMS-PROCESS-DEPTH`, revision 1.

Separate environmental resources and processing detail

Scope: Historical AD PROCESS-DEPTH

Stage: Historical AD PROCESS-DEPTH

Prerequisites: Review resource list for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-resource_list** Review resource list for this case.

   Applies when: Historical AD PROCESS-DEPTH

   Input: resource list

   Complete when: resource list agrees with environment resources outside interface.

   Linked step or source: resource_list

2. **item-high_level_flow** Review high level flow for this case.

   Applies when: Historical AD PROCESS-DEPTH

   Input: high level flow

   Complete when: high level flow agrees with architectural summary.

   Linked step or source: high_level_flow

3. **item-bottom_level_algorithm_detail** Review bottom level algorithm detail for this case.

   Applies when: Historical AD PROCESS-DEPTH

   Input: bottom level algorithm detail

   Complete when: bottom level algorithm detail agrees with detailed design.

   Linked step or source: bottom_level_algorithm_detail

interpretation: Exclude interface items from the resource list. Summarize high-level control and data flow; exhaustive bottom-level processing belongs in detailed design.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §5.6.5.1.7–5.6.5.1.9, PDF p. 66–67. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
