# Select the SADT flows for historical requirements review

Resource `R-ESA-SR-ITEMS-SADT-FLOWS`, revision 1.

Select the SADT flows for historical requirements review

Scope: Historical SR SADT-FLOWS

Stage: Historical SR SADT-FLOWS

Prerequisites: Review data flow for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-data_flow** Review data flow for this case.

   Applies when: Historical SR SADT-FLOWS

   Input: data flow

   Complete when: data flow agrees with retain.

   Linked step or source: data_flow

2. **item-mechanism_flow** Review mechanism flow for this case.

   Applies when: Historical SR SADT-FLOWS

   Input: mechanism flow

   Complete when: mechanism flow agrees with suppress.

   Linked step or source: mechanism_flow

3. **item-real_time_control** Review real time control for this case.

   Applies when: Historical SR SADT-FLOWS

   Input: real time control

   Complete when: real time control agrees with include when needed.

   Linked step or source: real_time_control

interpretation: Show data flow. Suppress mechanism flows during SR; control flows can be needed for real-time operation.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §3.3.3, PDF p. 30. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
