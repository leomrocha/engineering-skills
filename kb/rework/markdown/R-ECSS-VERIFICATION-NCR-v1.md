# Ecss Verification Ncr

Resource `R-ECSS-VERIFICATION-NCR`, revision 1.

When a verification nonconformity is detected, the supplier raises the applicable nonconformance record and sends verification results to the control board for review.

Scope: Applicable project baseline adopts ECSS-E-ST-10-02C Rev.1, 2018-02-01 / ECSS-VERIFICATION-NCR

1. **item-detected-nonconformity** Identify detected nonconformity for this case.

   Applies when: Applicable project baseline adopts ECSS-E-ST-10-02C Rev.1, 2018-02-01 / ECSS-VERIFICATION-NCR

   Input: detected_nonconformity

   Complete when: Case record or observation identified.

   Linked step or source: step-detected-nonconformity

2. **item-ncr-ref** Identify ncr ref for this case.

   Applies when: Applicable project baseline adopts ECSS-E-ST-10-02C Rev.1, 2018-02-01 / ECSS-VERIFICATION-NCR

   Input: ncr_ref

   Complete when: Case record or observation identified.

   Linked step or source: step-ncr-ref

3. **item-verification-report** Identify verification report for this case.

   Applies when: Applicable project baseline adopts ECSS-E-ST-10-02C Rev.1, 2018-02-01 / ECSS-VERIFICATION-NCR

   Input: verification_report

   Complete when: Case record or observation identified.

   Linked step or source: step-verification-report

4. **item-is-referred-to-board** Assess referred to board for this case.

   Applies when: Applicable project baseline adopts ECSS-E-ST-10-02C Rev.1, 2018-02-01 / ECSS-VERIFICATION-NCR

   Input: is_referred_to_board

   Complete when: Reviewer confirms the condition.

   Linked step or source: step-is-referred-to-board

authority: requirement

issuer: ECSS

publication_type: standard

Source: ECSS, Verification, ECSS-E-ST-10-02C Rev.1, 2018-02-01, 5.3.1(c–d), printed p. 22. https://ecss.nl/wp-content/uploads/2018/02/ECSS-E-ST-10-02C-Rev.1(1February2018).pdf
