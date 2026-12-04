# Route historical SSADM activities to ESA phases

Resource `R-ESA-AD-ITEMS-SSADM-PHASE`, revision 1.

Route historical SSADM activities to ESA phases

Scope: Historical AD SSADM-PHASE

Stage: Historical AD SSADM-PHASE

Prerequisites: Review current situation for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-current_situation** Review current situation for this case.

   Applies when: Historical AD SSADM-PHASE

   Input: current situation

   Complete when: current situation agrees with UR.

   Linked step or source: current_situation

2. **item-requirements** Review requirements for this case.

   Applies when: Historical AD SSADM-PHASE

   Input: requirements

   Complete when: requirements agrees with SR.

   Linked step or source: requirements

3. **item-activities_three_to_six** Review activities three to six for this case.

   Applies when: Historical AD SSADM-PHASE

   Input: activities three to six

   Complete when: activities three to six agrees with AD.

   Linked step or source: activities_three_to_six

4. **item-cross_check** Review cross check for this case.

   Applies when: Historical AD SSADM-PHASE

   Input: cross check

   Complete when: cross check agrees with data and process models.

   Linked step or source: cross_check

interpretation: Current-situation analysis belongs to UR and requirements to SR; option selection, logical data/process design and physical design follow during AD. Check the data model against the process model before proceeding.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §3.2.3, PDF p. 44. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
