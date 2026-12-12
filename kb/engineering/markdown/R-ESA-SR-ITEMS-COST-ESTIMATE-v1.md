# Distinguish the whole-project and architectural estimates

Resource `R-ESA-SR-ITEMS-COST-ESTIMATE`, revision 1.

Distinguish the whole-project and architectural estimates

Scope: Historical SR COST-ESTIMATE

Stage: Historical SR COST-ESTIMATE

Prerequisites: Review total cost for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-total_cost** Review total cost for this case.

   Applies when: Historical SR COST-ESTIMATE

   Input: total cost

   Complete when: total cost agrees with estimate with accuracy goal.

   Linked step or source: total_cost

2. **item-AD_effort** Review AD effort for this case.

   Applies when: Historical SR COST-ESTIMATE

   Input: AD effort

   Complete when: AD effort agrees with precise estimate.

   Linked step or source: AD_effort

3. **item-accuracy_goal** Review accuracy goal for this case.

   Applies when: Historical SR COST-ESTIMATE

   Input: accuracy goal

   Complete when: accuracy goal agrees with better than 30 percent.

   Linked step or source: accuracy_goal

interpretation: The historical plan asks for precise AD-phase effort and an estimate of total project cost. Better than 30 percent accuracy is an effort target for total cost; no observed project cost is asserted.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §6.2, PDF p. 55. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
