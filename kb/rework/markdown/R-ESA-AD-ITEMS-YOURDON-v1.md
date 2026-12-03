# Map four Yourdon model views to their historical phases

Resource `R-ESA-AD-ITEMS-YOURDON`, revision 1.

Map four Yourdon model views to their historical phases

Scope: Historical AD YOURDON

Stage: Historical AD YOURDON

Prerequisites: Review current physical for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-current_physical** Review current physical for this case.

   Applies when: Historical AD YOURDON

   Input: current physical

   Complete when: current physical agrees with SR.

   Linked step or source: current_physical

2. **item-current_logical** Review current logical for this case.

   Applies when: Historical AD YOURDON

   Input: current logical

   Complete when: current logical agrees with SR.

   Linked step or source: current_logical

3. **item-required_logical** Review required logical for this case.

   Applies when: Historical AD YOURDON

   Input: required logical

   Complete when: required logical agrees with SR.

   Linked step or source: required_logical

4. **item-required_physical** Review required physical for this case.

   Applies when: Historical AD YOURDON

   Input: required physical

   Complete when: required physical agrees with AD.

   Linked step or source: required_physical

interpretation: The current physical model is studied in requirements definition; the required physical model is prepared in architectural design.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §3.2.1, Table 3.2.1, PDF p. 42. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
