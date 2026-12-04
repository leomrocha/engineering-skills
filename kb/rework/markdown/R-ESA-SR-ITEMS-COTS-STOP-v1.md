# Check the stopping criterion when an existing product is proposed

Resource `R-ESA-SR-ITEMS-COTS-STOP`, revision 1.

Check the stopping criterion when an existing product is proposed

Scope: Historical SR COTS-STOP

Stage: Historical SR COTS-STOP

Prerequisites: Review supplied product for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-supplied_product** Review supplied product for this case.

   Applies when: Historical SR COTS-STOP

   Input: supplied product

   Complete when: supplied product agrees with constraint only.

   Linked step or source: supplied_product

2. **item-missing_user_operation** Review missing user operation for this case.

   Applies when: Historical SR COTS-STOP

   Input: missing user operation

   Complete when: missing user operation agrees with continue decomposition.

   Linked step or source: missing_user_operation

3. **item-product_capability_check** Review product capability check for this case.

   Applies when: Historical SR COTS-STOP

   Input: product capability check

   Complete when: product capability check agrees with design stage.

   Linked step or source: product_capability_check

interpretation: A required database product does not by itself establish capability coverage. Continue decomposition until the required selection operation is represented and check the product at design time.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.3.1, PDF p. 13. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
