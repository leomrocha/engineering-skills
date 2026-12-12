# Ecss Cm Status Retrieval

Resource `R-ECSS-CM-STATUS-RETRIEVAL`, revision 1.

The configuration status accounting system must allow actors to record, store and retrieve configuration baseline status.

Scope: Applicable project baseline adopts ECSS-M-ST-40C Rev.1 / ECSS-CM-STATUS-RETRIEVAL

1. **item-baseline-id** Identify baseline id for this case.

   Applies when: Applicable project baseline adopts ECSS-M-ST-40C Rev.1 / ECSS-CM-STATUS-RETRIEVAL

   Input: baseline_id

   Complete when: Case record or observation identified.

   Linked step or source: step-baseline-id

2. **item-recorded-status** Identify recorded status for this case.

   Applies when: Applicable project baseline adopts ECSS-M-ST-40C Rev.1 / ECSS-CM-STATUS-RETRIEVAL

   Input: recorded_status

   Complete when: Case record or observation identified.

   Linked step or source: step-recorded-status

3. **item-is-status-retrievable** Assess status retrievable for this case.

   Applies when: Applicable project baseline adopts ECSS-M-ST-40C Rev.1 / ECSS-CM-STATUS-RETRIEVAL

   Input: is_status_retrievable

   Complete when: Reviewer confirms the condition.

   Linked step or source: step-is-status-retrievable

authority: requirement

issuer: ECSS

publication_type: technical standard

Source: ECSS, Configuration and information management, ECSS-M-ST-40C Rev.1, 5.3.3.1(a), printed pp. 41–42. https://ecss.nl/wp-content/uploads/standards/ecss-m/ECSS-M-ST-40C_Rev.16March2009.pdf
