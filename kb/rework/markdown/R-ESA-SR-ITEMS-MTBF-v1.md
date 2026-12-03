# Identify both distinct published reliability examples

Resource `R-ESA-SR-ITEMS-MTBF`, revision 1.

Identify both distinct published reliability examples

Scope: Historical SR MTBF

Stage: Historical SR MTBF

Prerequisites: Review mean interval weeks for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-mean_interval_weeks** Review mean interval weeks for this case.

   Applies when: Historical SR MTBF

   Input: mean interval weeks

   Complete when: mean interval weeks agrees with 4.

   Linked step or source: mean_interval_weeks

2. **item-averaging_window_months** Review averaging window months for this case.

   Applies when: Historical SR MTBF

   Input: averaging window months

   Complete when: averaging window months agrees with 6.

   Linked step or source: averaging_window_months

3. **item-minimum_interval_days** Review minimum interval days for this case.

   Applies when: Historical SR MTBF

   Input: minimum interval days

   Complete when: minimum interval days agrees with 5.

   Linked step or source: minimum_interval_days

4. **item-minimum_relation** Review minimum relation for this case.

   Applies when: Historical SR MTBF

   Input: minimum relation

   Complete when: minimum relation agrees with strictly greater than.

   Linked step or source: minimum_relation

interpretation: The first example sets a four-week mean between severe failures over six months. The separate minimum interval example requires strictly more than five days.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.12, examples after Table 2.3.12, PDF p. 22. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
