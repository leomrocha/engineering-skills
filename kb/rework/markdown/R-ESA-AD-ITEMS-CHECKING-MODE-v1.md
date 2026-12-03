# Review selectable consistency checking and concurrent nonlocal edits

Resource `R-ESA-AD-ITEMS-CHECKING-MODE`, revision 1.

Review selectable consistency checking and concurrent nonlocal edits

Scope: Historical AD CHECKING-MODE

Stage: Historical AD CHECKING-MODE

Prerequisites: Review immediate strict for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-immediate_strict** Review immediate strict for this case.

   Applies when: Historical AD CHECKING-MODE

   Input: immediate strict

   Complete when: immediate strict agrees with reject invalid edit.

   Linked step or source: immediate_strict

2. **item-batch** Review batch for this case.

   Applies when: Historical AD CHECKING-MODE

   Input: batch

   Complete when: batch agrees with defer checking to session end.

   Linked step or source: batch

3. **item-monitor** Review monitor for this case.

   Applies when: Historical AD CHECKING-MODE

   Input: monitor

   Complete when: monitor agrees with warn when edit occurs.

   Linked step or source: monitor

4. **item-invalid_nonlocal_edit** Review invalid nonlocal edit for this case.

   Applies when: Historical AD CHECKING-MODE

   Input: invalid nonlocal edit

   Complete when: invalid nonlocal edit agrees with reject immediately.

   Linked step or source: invalid_nonlocal_edit

interpretation: Interactive strict checking rejects an invalid change. Batch checking evaluates accumulated edits later. The warning mode reports problems immediately. In multiuser work an invalid edit affecting others is rejected immediately.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), Appendix E, items 19–20, PDF p. 82. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
