# Review the detailed-design planning evidence

Resource `R-ESA-AD-ITEMS-DD-COST-NETWORK`, revision 1.

Review the detailed-design planning evidence

Scope: Historical AD DD-COST-NETWORK

Stage: Historical AD DD-COST-NETWORK

Prerequisites: Review total cost for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-total_cost** Review total cost for this case.

   Applies when: Historical AD DD-COST-NETWORK

   Input: total cost

   Complete when: total cost agrees with whole project.

   Linked step or source: total_cost

2. **item-accuracy_goal** Review accuracy goal for this case.

   Applies when: Historical AD DD-COST-NETWORK

   Input: accuracy goal

   Complete when: accuracy goal agrees with better than ten percent.

   Linked step or source: accuracy_goal

3. **item-work_breakdown** Review work breakdown for this case.

   Applies when: Historical AD DD-COST-NETWORK

   Input: work breakdown

   Complete when: work breakdown agrees with component decomposition.

   Linked step or source: work_breakdown

4. **item-network** Review network for this case.

   Applies when: Historical AD DD-COST-NETWORK

   Input: network

   Complete when: network agrees with coding testing integration dependencies.

   Linked step or source: network

interpretation: Record the total project estimate, strive for accuracy better than ten percent, tie work packages to the component decomposition and show the relationships among coding, tests and integration in the work network.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §6.2, PDF p. 69. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
