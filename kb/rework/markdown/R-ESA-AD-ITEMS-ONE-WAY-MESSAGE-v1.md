# Review a one-way control path

Resource `R-ESA-AD-ITEMS-ONE-WAY-MESSAGE`, revision 1.

Review a one-way control path

Scope: Historical AD ONE-WAY-MESSAGE

Stage: Historical AD ONE-WAY-MESSAGE

Prerequisites: Review no acknowledgment for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-no_acknowledgment** Review no acknowledgment for this case.

   Applies when: Historical AD ONE-WAY-MESSAGE

   Input: no acknowledgment

   Complete when: no acknowledgment agrees with sender independent of receiver state.

   Linked step or source: no_acknowledgment

2. **item-timing** Review timing for this case.

   Applies when: Historical AD ONE-WAY-MESSAGE

   Input: timing

   Complete when: timing agrees with consider verification consequences.

   Linked step or source: timing

interpretation: Without a handshake the sender should not rely on the receiver having reached any particular state. Account for nondeterministic timing in design verification.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §2.4.3.2, PDF p. 36. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
