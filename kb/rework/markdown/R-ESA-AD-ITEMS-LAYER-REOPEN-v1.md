# Reopen a design decision affected by lower-level findings

Resource `R-ESA-AD-ITEMS-LAYER-REOPEN`, revision 1.

Reopen a design decision affected by lower-level findings

Scope: Historical AD LAYER-REOPEN

Stage: Historical AD LAYER-REOPEN

Prerequisites: Review new consequence for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-new_consequence** Review new consequence for this case.

   Applies when: Historical AD LAYER-REOPEN

   Input: new consequence

   Complete when: new consequence agrees with review affected higher level.

   Linked step or source: new_consequence

2. **item-advance** Review advance for this case.

   Applies when: Historical AD LAYER-REOPEN

   Input: advance

   Complete when: advance agrees with reviewed clear layer.

   Linked step or source: advance

interpretation: After developing the next abstraction layer, revisit higher-level choices if new consequences emerge. A review should establish clarity and consistency before further decomposition.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §2.3.3, PDF p. 24. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
