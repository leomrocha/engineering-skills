# Resolve inherited nonfunctional requirements within the guide’s hierarchy

Resource `R-ESA-SR-ITEMS-LOCAL-OVERRIDE`, revision 1.

Resolve inherited nonfunctional requirements within the guide’s hierarchy

Scope: Historical SR LOCAL-OVERRIDE

Stage: Historical SR LOCAL-OVERRIDE

Prerequisites: Review child with same type for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-child_with_same_type** Review child with same type for this case.

   Applies when: Historical SR LOCAL-OVERRIDE

   Input: child with same type

   Complete when: child with same type agrees with child requirement.

   Linked step or source: child_with_same_type

2. **item-sibling_without_override** Review sibling without override for this case.

   Applies when: Historical SR LOCAL-OVERRIDE

   Input: sibling without override

   Complete when: sibling without override agrees with inherited requirement.

   Linked step or source: sibling_without_override

interpretation: Nonfunctional requirements apply down the functional hierarchy. A lower-level statement of the same type supersedes its ancestor for that branch. The ancestor still applies to unaffected branches.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §5.6.3, PDF p. 52. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
