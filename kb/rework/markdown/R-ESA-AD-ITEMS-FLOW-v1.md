# Trace approved inputs to phase deliverables

Resource `R-ESA-AD-ITEMS-FLOW`, revision 1.

Trace approved inputs to phase deliverables

Scope: Historical AD FLOW

Stage: Historical AD FLOW

Prerequisites: Review approved input for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-approved_input** Review approved input for this case.

   Applies when: Historical AD FLOW

   Input: approved input

   Complete when: approved input agrees with SRD.

   Linked step or source: approved_input

2. **item-model_view** Review model view for this case.

   Applies when: Historical AD FLOW

   Input: model view

   Complete when: model view agrees with physical.

   Linked step or source: model_view

3. **item-phase_document** Review phase document for this case.

   Applies when: Historical AD FLOW

   Input: phase document

   Complete when: phase document agrees with ADD.

   Linked step or source: phase_document

4. **item-test_plan_section** Review test plan section for this case.

   Applies when: Historical AD FLOW

   Input: test plan section

   Complete when: test plan section agrees with SVVP/IT.

   Linked step or source: test_plan_section

interpretation: The diagram distinguishes the approved phase input, the model used in preparing the phase document, and the test-plan output.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), Figure 2.1, PDF p. 12. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
