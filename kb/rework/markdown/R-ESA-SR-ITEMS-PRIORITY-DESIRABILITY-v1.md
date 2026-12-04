# Distinguish desirability from phased-delivery timing

Resource `R-ESA-SR-ITEMS-PRIORITY-DESIRABILITY`, revision 1.

Distinguish desirability from phased-delivery timing

Scope: Historical SR PRIORITY-DESIRABILITY

Stage: Historical SR PRIORITY-DESIRABILITY

Prerequisites: Review essential flag for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-essential_flag** Review essential flag for this case.

   Applies when: Historical SR PRIORITY-DESIRABILITY

   Input: essential flag

   Complete when: essential flag agrees with acceptance.

   Linked step or source: essential_flag

2. **item-desirability** Review desirability for this case.

   Applies when: Historical SR PRIORITY-DESIRABILITY

   Input: desirability

   Complete when: desirability agrees with nonessential preference.

   Linked step or source: desirability

3. **item-priority** Review priority for this case.

   Applies when: Historical SR PRIORITY-DESIRABILITY

   Input: priority

   Complete when: priority agrees with delivery order.

   Linked step or source: priority

interpretation: Essential status addresses acceptance, desirability distinguishes optional features, and phased-delivery priority addresses order of availability.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §5.6.3, PDF p. 53. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
