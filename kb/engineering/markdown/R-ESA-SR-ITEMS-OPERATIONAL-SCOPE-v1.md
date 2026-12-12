# Distinguish operator-facing requirements from implementation choices

Resource `R-ESA-SR-ITEMS-OPERATIONAL-SCOPE`, revision 1.

Distinguish operator-facing requirements from implementation choices

Scope: Historical SR OPERATIONAL-SCOPE

Stage: Historical SR OPERATIONAL-SCOPE

Prerequisites: Review schedule for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-schedule** Review schedule for this case.

   Applies when: Historical SR OPERATIONAL-SCOPE

   Input: schedule

   Complete when: schedule agrees with operational requirement.

   Linked step or source: schedule

2. **item-operator_dialogue** Review operator dialogue for this case.

   Applies when: Historical SR OPERATIONAL-SCOPE

   Input: operator dialogue

   Complete when: operator dialogue agrees with operational requirement.

   Linked step or source: operator_dialogue

3. **item-user_efficiency** Review user efficiency for this case.

   Applies when: Historical SR OPERATIONAL-SCOPE

   Input: user efficiency

   Complete when: user efficiency agrees with ergonomic performance.

   Linked step or source: user_efficiency

4. **item-mandated_input_method** Review mandated input method for this case.

   Applies when: Historical SR OPERATIONAL-SCOPE

   Input: mandated input method

   Complete when: mandated input method agrees with trace to user.

   Linked step or source: mandated_input_method

interpretation: Operating periods, human interaction and ergonomic efficiency can constrain operation. A physical input method can be required if the user specified it.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.4, PDF p. 18. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
