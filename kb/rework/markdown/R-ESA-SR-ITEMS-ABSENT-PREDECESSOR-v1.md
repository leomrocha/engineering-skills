# Tailor analysis when there is no current predecessor to model

Resource `R-ESA-SR-ITEMS-ABSENT-PREDECESSOR`, revision 1.

Tailor analysis when there is no current predecessor to model

Scope: Historical SR ABSENT-PREDECESSOR

Stage: Historical SR ABSENT-PREDECESSOR

Prerequisites: Review existing data processing replacement for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-existing_data_processing_replacement** Review existing data processing replacement for this case.

   Applies when: Historical SR ABSENT-PREDECESSOR

   Input: existing data processing replacement

   Complete when: existing data processing replacement agrees with study predecessor models.

   Linked step or source: existing_data_processing_replacement

2. **item-unavailable_predecessor** Review unavailable predecessor for this case.

   Applies when: Historical SR ABSENT-PREDECESSOR

   Input: unavailable predecessor

   Complete when: unavailable predecessor agrees with tailor relevant modeling activities.

   Linked step or source: unavailable_predecessor

interpretation: The DeMarco approach can draw from an existing system. If the former system has been retired or never existed, avoid fabricating current models; select relevant activities from the usual modeling stages.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §3.3.1, PDF p. 28. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
