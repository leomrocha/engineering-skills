# Check the functional node-to-requirement mapping

Resource `R-ESA-SR-ITEMS-NODE-MAPPING`, revision 1.

Check the functional node-to-requirement mapping

Scope: Historical SR NODE-MAPPING

Stage: Historical SR NODE-MAPPING

Prerequisites: Review functional mapping for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-functional_mapping** Review functional mapping for this case.

   Applies when: Historical SR NODE-MAPPING

   Input: functional mapping

   Complete when: functional mapping agrees with one functional requirement per logical node.

   Linked step or source: functional_mapping

2. **item-operation** Review operation for this case.

   Applies when: Historical SR NODE-MAPPING

   Input: operation

   Complete when: operation agrees with transformation of inputs into outputs.

   Linked step or source: operation

3. **item-performance** Review performance for this case.

   Applies when: Historical SR NODE-MAPPING

   Input: performance

   Complete when: performance agrees with linked performance requirement.

   Linked step or source: performance

4. **item-description** Review description for this case.

   Applies when: Historical SR NODE-MAPPING

   Input: description

   Complete when: description agrees with required behavior.

   Linked step or source: description

interpretation: In this logical modeling method associate a functional requirement with a model node. Specify transformations between identified inputs and outputs, associated performance and the required behavior. This does not require one SRD requirement for each URD requirement.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.1, PDF p. 15–16. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
