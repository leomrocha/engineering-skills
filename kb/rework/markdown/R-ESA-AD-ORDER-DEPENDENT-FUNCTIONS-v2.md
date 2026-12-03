# Order Dependent Functions

Resource `R-ESA-AD-ORDER-DEPENDENT-FUNCTIONS`, revision 2.

For the manual’s simple functional scheduling example, identify direct and indirect data dependencies before proposing independent execution.

Scope: Historical ESA software architectural design / order dependent functions

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-logical-model** Identify the design’s logical function model.

   Applies when: Historical ESA software architectural design / order dependent functions

   Input: logical_model

   Complete when: A named case record or value is supplied.

   Linked step or source: s-logical-model

2. **i-is-independent** Review the proposed independent functions for direct or indirect exchanges.

   Applies when: Historical ESA software architectural design / order dependent functions

   Input: is_independent

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-independent

3. **i-schedule-record** Locate the proposed scheduling relationship.

   Applies when: Historical ESA software architectural design / order dependent functions

   Input: schedule_record

   Complete when: A named case record or value is supplied.

   Linked step or source: s-schedule-record

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

correction_scope: Encoding locator corrected against issuer PDF. Source edition unchanged.

official_pdf_page: 36

official_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), § 2.4.3.1, Sequential And Parallel Control Flow, printed 28, PDF p. 36. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
