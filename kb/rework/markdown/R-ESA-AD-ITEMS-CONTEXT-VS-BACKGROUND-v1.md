# Route external interface descriptions separately from project background

Resource `R-ESA-AD-ITEMS-CONTEXT-VS-BACKGROUND`, revision 1.

Route external interface descriptions separately from project background

Scope: Historical AD CONTEXT-VS-BACKGROUND

Stage: Historical AD CONTEXT-VS-BACKGROUND

Prerequisites: Review cost benefit summary for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-cost_benefit_summary** Review cost benefit summary for this case.

   Applies when: Historical AD CONTEXT-VS-BACKGROUND

   Input: cost benefit summary

   Complete when: cost benefit summary agrees with system overview.

   Linked step or source: cost_benefit_summary

2. **item-external_interfaces** Review external interfaces for this case.

   Applies when: Historical AD CONTEXT-VS-BACKGROUND

   Input: external interfaces

   Complete when: external interfaces agrees with system context.

   Linked step or source: external_interfaces

3. **item-neighbor_relationships** Review neighbor relationships for this case.

   Applies when: Historical AD CONTEXT-VS-BACKGROUND

   Input: neighbor relationships

   Complete when: neighbor relationships agrees with context or block diagram.

   Linked step or source: neighbor_relationships

interpretation: The overview can summarize the rationale and benefits of the architecture. The context section identifies all external interfaces and relates the system to its neighbors using a context or block diagram.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §5.6.2–5.6.3, PDF p. 62. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
