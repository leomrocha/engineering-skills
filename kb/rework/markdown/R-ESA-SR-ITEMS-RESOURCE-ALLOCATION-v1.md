# Review established subsystem resource allocations

Resource `R-ESA-SR-ITEMS-RESOURCE-ALLOCATION`, revision 1.

Review established subsystem resource allocations

Scope: Historical SR RESOURCE-ALLOCATION

Stage: Historical SR RESOURCE-ALLOCATION

Prerequisites: Review system allocated budget for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-system_allocated_budget** Review system allocated budget for this case.

   Applies when: Historical SR RESOURCE-ALLOCATION

   Input: system allocated budget

   Complete when: system allocated budget agrees with respect existing subsystem allocation.

   Linked step or source: system_allocated_budget

2. **item-resource_distribution** Review resource distribution for this case.

   Applies when: Historical SR RESOURCE-ALLOCATION

   Input: resource distribution

   Complete when: resource distribution agrees with design decision unless constrained.

   Linked step or source: resource_distribution

3. **item-example_disk_limit** Review example disk limit for this case.

   Applies when: Historical SR RESOURCE-ALLOCATION

   Input: example disk limit

   Complete when: example disk limit agrees with illustrative only.

   Linked step or source: example_disk_limit

interpretation: Record limits on available resources separately from implementation proposals. Observe a system-level allocation where present; embedded limits can be fixed. The cited disk example is illustrative, not a platform minimum.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.5, PDF p. 18–19. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
