# Locate the authoritative interface data description

Resource `R-ESA-AD-ITEMS-INTERFACE-DUPLICATION`, revision 1.

Locate the authoritative interface data description

Scope: Historical AD INTERFACE-DUPLICATION

Stage: Historical AD INTERFACE-DUPLICATION

Prerequisites: Review shared message contents for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-shared_message_contents** Review shared message contents for this case.

   Applies when: Historical AD INTERFACE-DUPLICATION

   Input: shared message contents

   Complete when: shared message contents agrees with separate data component.

   Linked step or source: shared_message_contents

2. **item-internal_interface** Review internal interface for this case.

   Applies when: Historical AD INTERFACE-DUPLICATION

   Input: internal interface

   Complete when: internal interface agrees with ADD.

   Linked step or source: internal_interface

3. **item-cross_system_interface** Review cross system interface for this case.

   Applies when: Historical AD INTERFACE-DUPLICATION

   Input: cross system interface

   Complete when: cross system interface agrees with ICD.

   Linked step or source: cross_system_interface

interpretation: Define shared data content once. Component interfaces refer to the shared definition; interactions inside the system belong in the ADD and cross-system interfaces in an ICD.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §5.6.5.1.6, PDF p. 65–66. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
