# Case Interchange

Resource `R-ESA-SR-CASE-INTERCHANGE`, revision 1.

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

inputs: Project method and required exchange or repository capabilities.

limits: Selection does not authorize tool execution.

outputs: Documented capability assessment.

tool_version: Unspecified in source; assess the candidate version separately.

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), APPENDIX E, Case Tool Selection Criteria, printed p. E-1. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
