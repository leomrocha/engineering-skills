# Keep feasibility estimates and requirements trace links separate

Resource `R-ESA-AD-ITEMS-ESTIMATE-MATRIX`, revision 1.

Keep feasibility estimates and requirements trace links separate

Scope: Historical AD ESTIMATE-MATRIX

Stage: Historical AD ESTIMATE-MATRIX

Prerequisites: Review estimate scope for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-estimate_scope** Review estimate scope for this case.

   Applies when: Historical AD ESTIMATE-MATRIX

   Input: estimate scope

   Complete when: estimate scope agrees with build operate maintain.

   Linked step or source: estimate_scope

2. **item-multiple_design_elements** Review multiple design elements for this case.

   Applies when: Historical AD ESTIMATE-MATRIX

   Input: multiple design elements

   Complete when: multiple design elements agrees with one-to-many trace allowed.

   Linked step or source: multiple_design_elements

interpretation: Resource estimates cover building, operating, and maintaining the software. The separate trace table admits one-to-many links between a requirement and design elements.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §5.6.6–5.6.7, PDF p. 67. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
