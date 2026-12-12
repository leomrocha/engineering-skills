# Replay the example failure classification

Resource `R-ESA-SR-ITEMS-CLASS`, revision 1.

Replay the example failure classification

Scope: Historical SR CLASS

Stage: Historical SR CLASS

Prerequisites: Review cannot continue for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-cannot_continue** Review cannot continue for this case.

   Applies when: Historical SR CLASS

   Input: cannot continue

   Complete when: cannot continue agrees with severe.

   Linked step or source: cannot_continue

2. **item-continues_reduced** Review continues reduced for this case.

   Applies when: Historical SR CLASS

   Input: continues reduced

   Complete when: continues reduced agrees with warning.

   Linked step or source: continues_reduced

3. **item-continues_normal** Review continues normal for this case.

   Applies when: Historical SR CLASS

   Input: continues normal

   Complete when: continues normal agrees with information.

   Linked step or source: continues_normal

interpretation: The illustrative severity labels depend on whether operations continue and whether capability is reduced. No project severity classification is inferred.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.12, printed Table 2.3.12, PDF p. 22. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
