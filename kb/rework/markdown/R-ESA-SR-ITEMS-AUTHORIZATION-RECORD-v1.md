# Describe the authorized access record

Resource `R-ESA-SR-ITEMS-AUTHORIZATION-RECORD`, revision 1.

Describe the authorized access record

Scope: Historical SR AUTHORIZATION-RECORD

Stage: Historical SR AUTHORIZATION-RECORD

Prerequisites: Review authorized access record for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-authorized_access_record** Review authorized access record for this case.

   Applies when: Historical SR AUTHORIZATION-RECORD

   Input: authorized access record

   Complete when: authorized access record agrees with level and frequency.

   Linked step or source: authorized_access_record

2. **item-unauthorized_user_scope** Review unauthorized user scope for this case.

   Applies when: Historical SR AUTHORIZATION-RECORD

   Input: unauthorized user scope

   Complete when: unauthorized user scope agrees with describe where prevention required.

   Linked step or source: unauthorized_user_scope

3. **item-physical_protection** Review physical protection for this case.

   Applies when: Historical SR AUTHORIZATION-RECORD

   Input: physical protection

   Complete when: physical protection agrees with may be specified.

   Linked step or source: physical_protection

interpretation: For this desk review record permitted access levels and frequency; where unauthorized use is to be prevented, identify the relevant user type. Physical protection may also be specified.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.9, PDF p. 19–20. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
