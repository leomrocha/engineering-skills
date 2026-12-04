# Check the model at successive decomposition iterations

Resource `R-ESA-SR-ITEMS-RESTRUCTURE`, revision 1.

Check the model at successive decomposition iterations

Scope: Historical SR RESTRUCTURE

Stage: Historical SR RESTRUCTURE

Prerequisites: Review interface evidence for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-interface_evidence** Review interface evidence for this case.

   Applies when: Historical SR RESTRUCTURE

   Input: interface evidence

   Complete when: interface evidence agrees with I/O counts and neighboring functions.

   Linked step or source: interface_evidence

2. **item-leaf_processing** Review leaf processing for this case.

   Applies when: Historical SR RESTRUCTURE

   Input: leaf processing

   Complete when: leaf processing agrees with brief description.

   Linked step or source: leaf_processing

3. **item-later_refinement** Review later refinement for this case.

   Applies when: Historical SR RESTRUCTURE

   Input: later refinement

   Complete when: later refinement agrees with restructure functions and data.

   Linked step or source: later_refinement

4. **item-data_level** Review data level for this case.

   Applies when: Historical SR RESTRUCTURE

   Input: data level

   Complete when: data level agrees with match function abstraction.

   Linked step or source: data_level

interpretation: Review both I/O counts and distinct neighboring functions. Describe processing briefly at the leaves. Later iterations restructure data and functions to reduce interfaces, with data at the proper abstraction level.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.3.1, PDF p. 13. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
