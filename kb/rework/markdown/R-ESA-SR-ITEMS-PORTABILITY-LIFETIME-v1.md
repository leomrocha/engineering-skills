# Review portability over the expected service life

Resource `R-ESA-SR-ITEMS-PORTABILITY-LIFETIME`, revision 1.

Review portability over the expected service life

Scope: Historical SR PORTABILITY-LIFETIME

Stage: Historical SR PORTABILITY-LIFETIME

Prerequisites: Review alternate environments for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-alternate_environments** Review alternate environments for this case.

   Applies when: Historical SR PORTABILITY-LIFETIME

   Input: alternate environments

   Complete when: alternate environments agrees with named platforms.

   Linked step or source: alternate_environments

2. **item-tradeoffs** Review tradeoffs for this case.

   Applies when: Historical SR PORTABILITY-LIFETIME

   Input: tradeoffs

   Complete when: tradeoffs agrees with performance and build effort.

   Linked step or source: tradeoffs

3. **item-lifetime_basis** Review lifetime basis for this case.

   Applies when: Historical SR PORTABILITY-LIFETIME

   Input: lifetime basis

   Complete when: lifetime basis agrees with hardware operating system and software.

   Linked step or source: lifetime_basis

interpretation: Identify alternate platforms and weigh lifetime of hardware, operating system and software against cost and timing effects. A distinct development platform may also drive portability.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.10, PDF p. 20. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
