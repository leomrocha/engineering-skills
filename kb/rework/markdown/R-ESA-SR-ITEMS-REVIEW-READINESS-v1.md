# Distinguish review preparations from the formal disposition

Resource `R-ESA-SR-ITEMS-REVIEW-READINESS`, revision 1.

Distinguish review preparations from the formal disposition

Scope: Historical SR REVIEW-READINESS

Stage: Historical SR REVIEW-READINESS

Prerequisites: Review preparation for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-preparation** Review preparation for this case.

   Applies when: Historical SR REVIEW-READINESS

   Input: preparation

   Complete when: preparation agrees with internal walkthroughs and circulation.

   Linked step or source: preparation

2. **item-discrepancy_initiator** Review discrepancy initiator for this case.

   Applies when: Historical SR REVIEW-READINESS

   Input: discrepancy initiator

   Complete when: discrepancy initiator agrees with any participant.

   Linked step or source: discrepancy_initiator

3. **item-disposition** Review disposition for this case.

   Applies when: Historical SR REVIEW-READINESS

   Input: disposition

   Complete when: disposition agrees with accept or reject.

   Linked step or source: disposition

4. **item-technical_review** Review technical review for this case.

   Applies when: Historical SR REVIEW-READINESS

   Input: technical review

   Complete when: technical review agrees with design readiness and test-plan adequacy.

   Linked step or source: technical_review

interpretation: Use iterative internal walkthroughs before formal review. Circulate review material; any participant can raise a discrepancy, and the formal group accepts or rejects each. Evaluate readiness to design and adequacy of the test plan separately.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.6, PDF p. 23–24. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
