# Check the verification environment constraint

Resource `R-ESA-SR-ITEMS-VERIFICATION-ENVIRONMENT`, revision 1.

Check the verification environment constraint

Scope: Historical SR VERIFICATION-ENVIRONMENT

Stage: Historical SR VERIFICATION-ENVIRONMENT

Prerequisites: Review required test environment for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-required_test_environment** Review required test environment for this case.

   Applies when: Historical SR VERIFICATION-ENVIRONMENT

   Input: required test environment

   Complete when: required test environment agrees with verification constraint.

   Linked step or source: required_test_environment

2. **item-unavailable_operating_environment** Review unavailable operating environment for this case.

   Applies when: Historical SR VERIFICATION-ENVIRONMENT

   Input: unavailable operating environment

   Complete when: unavailable operating environment agrees with consider simulator reproducing operating behavior.

   Linked step or source: unavailable_operating_environment

3. **item-diagnostic_facility** Review diagnostic facility for this case.

   Applies when: Historical SR VERIFICATION-ENVIRONMENT

   Input: diagnostic facility

   Complete when: diagnostic facility agrees with verification provision.

   Linked step or source: diagnostic_facility

interpretation: Verification requirements can constrain a verification method, diagnostics or test facilities. A simulator represents the operating environment when pre-delivery exercise in the actual environment is unavailable.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.6, PDF p. 19. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
