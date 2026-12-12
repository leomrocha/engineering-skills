# Route failure frequency and consequence requirements

Resource `R-ESA-SR-ITEMS-FAILURE-RESPONSE`, revision 1.

Route failure frequency and consequence requirements

Scope: Historical SR FAILURE-RESPONSE

Stage: Historical SR FAILURE-RESPONSE

Prerequisites: Review allowable frequency for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-allowable_frequency** Review allowable frequency for this case.

   Applies when: Historical SR FAILURE-RESPONSE

   Input: allowable frequency

   Complete when: allowable frequency agrees with reliability.

   Linked step or source: allowable_frequency

2. **item-response_after_failure** Review response after failure for this case.

   Applies when: Historical SR FAILURE-RESPONSE

   Input: response after failure

   Complete when: response after failure agrees with safety.

   Linked step or source: response_after_failure

3. **item-controlled_equipment_can_cause_harm** Review controlled equipment can cause harm for this case.

   Applies when: Historical SR FAILURE-RESPONSE

   Input: controlled equipment can cause harm

   Complete when: controlled equipment can cause harm agrees with review as safety critical.

   Linked step or source: controlled_equipment_can_cause_harm

interpretation: Reliability addresses allowable frequency. Safety specifies what the system should do if a critical failure occurs. Controlled equipment that could harm people or property makes the software safety-critical under this guide.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.14, PDF p. 23. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
