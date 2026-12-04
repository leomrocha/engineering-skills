# Distinguish the first model from later behavioral coverage

Resource `R-ESA-SR-ITEMS-ROUTINE-FIRST`, revision 1.

Distinguish the first model from later behavioral coverage

Scope: Historical SR ROUTINE-FIRST

Stage: Historical SR ROUTINE-FIRST

Prerequisites: Review first iteration for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-first_iteration** Review first iteration for this case.

   Applies when: Historical SR ROUTINE-FIRST

   Input: first iteration

   Complete when: first iteration agrees with routine behavior.

   Linked step or source: first_iteration

2. **item-later_extension** Review later extension for this case.

   Applies when: Historical SR ROUTINE-FIRST

   Input: later extension

   Complete when: later extension agrees with nonroutine behavior as needed.

   Linked step or source: later_extension

3. **item-stop_basis** Review stop basis for this case.

   Applies when: Historical SR ROUTINE-FIRST

   Input: stop basis

   Complete when: stop basis agrees with required capabilities and modeling guidelines.

   Linked step or source: stop_basis

interpretation: Start the logical model with routine behavior. Extend it for startup, shutdown and error handling as needed; user capability coverage remains a stopping condition.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.3.1, PDF p. 13. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
