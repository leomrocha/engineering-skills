# Review design-phase configuration scope before the handoff

Resource `R-ESA-SR-ITEMS-CONFIGURATION-SET`, revision 1.

Review design-phase configuration scope before the handoff

Scope: Historical SR CONFIGURATION-SET

Stage: Historical SR CONFIGURATION-SET

Prerequisites: Review phase documents for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-phase_documents** Review phase documents for this case.

   Applies when: Historical SR CONFIGURATION-SET

   Input: phase documents

   Complete when: phase documents agrees with in configuration scope.

   Linked step or source: phase_documents

2. **item-CASE_outputs_if_created** Review CASE outputs if created for this case.

   Applies when: Historical SR CONFIGURATION-SET

   Input: CASE outputs if created

   Complete when: CASE outputs if created agrees with in configuration scope.

   Linked step or source: CASE_outputs_if_created

3. **item-prototype_code_if_created** Review prototype code if created for this case.

   Applies when: Historical SR CONFIGURATION-SET

   Input: prototype code if created

   Complete when: prototype code if created agrees with in configuration scope.

   Linked step or source: prototype_code_if_created

interpretation: The design-phase configuration plan addresses documents and any tool outputs or prototype code created in that phase. Review each applicable artifact class even if production software is not yet delivered.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §6.3, PDF p. 56. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
