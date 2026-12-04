# Review the disposition gate before detailed design

Resource `R-ESA-AD-ITEMS-RID-CLOSURE`, revision 1.

Review the disposition gate before detailed design

Scope: Historical AD RID-CLOSURE

Stage: Historical AD RID-CLOSURE

Prerequisites: Review all RIDs for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-all_RIDs** Review all RIDs for this case.

   Applies when: Historical AD RID-CLOSURE

   Input: all RIDs

   Complete when: all RIDs agrees with agreed disposition.

   Linked step or source: all_RIDs

2. **item-next_phase** Review next phase for this case.

   Applies when: Historical AD RID-CLOSURE

   Input: next phase

   Complete when: next phase agrees with explicit review decision.

   Linked step or source: next_phase

interpretation: The architectural review ends when all discrepancy dispositions are agreed. Reviewers then decide whether detailed design can start or another review cycle is needed.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §2.7, PDF p. 39. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
