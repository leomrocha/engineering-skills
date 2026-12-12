# Case Interchange

Resource `R-ESA-SR-CASE-INTERCHANGE`, revision 2.

For model interchange, the historical CASE tool checklist calls for examination of import, export, and documentation of the repository format.

Scope: Historical ESA software requirements definition / case interchange

Stage: requirements definition

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-is-import-supported** Check import support for the relevant CASE data.

   Applies when: Historical ESA software requirements definition / case interchange

   Input: is_import_supported

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-import-supported

2. **i-export-format** Identify a supported exchange format.

   Applies when: Historical ESA software requirements definition / case interchange

   Input: export_format

   Complete when: A named case record or value is supplied.

   Linked step or source: s-export-format

3. **i-repository-format-manual** Locate the documented repository format.

   Applies when: Historical ESA software requirements definition / case interchange

   Input: repository_format_manual

   Complete when: A named case record or value is supplied.

   Linked step or source: s-repository-format-manual

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

capabilities: For model interchange, the historical CASE tool checklist calls for examination of import, export, and documentation of the repository format.

correction_scope: Encoding locator corrected against issuer PDF. Source edition unchanged.

inputs: Project method and required exchange or repository capabilities.

limits: Selection does not authorize tool execution.

official_pdf_page: 67

official_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

outputs: Documented capability assessment.

tool_version: Unspecified in source; assess the candidate version separately.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), § APPENDIX E, Case Tool Selection Criteria, printed F-1, PDF p. 67 (contents lists E-1). https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
