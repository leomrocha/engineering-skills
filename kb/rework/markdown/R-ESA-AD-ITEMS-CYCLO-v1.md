# Replay the single sequential path example

Resource `R-ESA-AD-ITEMS-CYCLO`, revision 1.

Replay the single sequential path example

Scope: Historical AD CYCLO

Stage: Historical AD CYCLO

Prerequisites: Review edges for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-edges** Review edges for this case.

   Applies when: Historical AD CYCLO

   Input: edges

   Complete when: edges agrees with 1.

   Linked step or source: edges

2. **item-groups** Review groups for this case.

   Applies when: Historical AD CYCLO

   Input: groups

   Complete when: groups agrees with 2.

   Linked step or source: groups

3. **item-prose_addend** Review prose addend for this case.

   Applies when: Historical AD CYCLO

   Input: prose addend

   Complete when: prose addend agrees with 2.

   Linked step or source: prose_addend

4. **item-result_from_prose** Review result from prose for this case.

   Applies when: Historical AD CYCLO

   Input: result from prose

   Complete when: result from prose agrees with 1.

   Linked step or source: result_from_prose

5. **item-displayed_addend** Review displayed addend for this case.

   Applies when: Historical AD CYCLO

   Input: displayed addend

   Complete when: displayed addend agrees with 1.

   Linked step or source: displayed_addend

interpretation: The prose defines complexity as flow edges minus statement groups plus two. For one edge between two groups this yields one. The displayed arithmetic ends with +1 and incorrectly reports 1. The inconsistency is preserved.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), Table 2.3.3.2, row 4, PDF p. 30. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
