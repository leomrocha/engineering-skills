# Review the requirement-level description of an interface

Resource `R-ESA-SR-ITEMS-INTERFACE-EXPRESSION`, revision 1.

Review the requirement-level description of an interface

Scope: Historical SR INTERFACE-EXPRESSION

Stage: Historical SR INTERFACE-EXPRESSION

Prerequisites: Review classification for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-classification** Review classification for this case.

   Applies when: Historical SR INTERFACE-EXPRESSION

   Input: classification

   Complete when: classification agrees with medium and system boundary.

   Linked step or source: classification

2. **item-external_operation_reference** Review external operation reference for this case.

   Applies when: Historical SR INTERFACE-EXPRESSION

   Input: external operation reference

   Complete when: external operation reference agrees with when used and what transferred.

   Linked step or source: external_operation_reference

3. **item-byte_layout** Review byte layout for this case.

   Applies when: Historical SR INTERFACE-EXPRESSION

   Input: byte layout

   Complete when: byte layout agrees with defer unless constrained.

   Linked step or source: byte_layout

interpretation: Distinguish the boundary crossing and the medium. An external component reference should identify when the operation is used and what flows. Physical layout is normally deferred unless externally constrained.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.3, PDF p. 17. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
