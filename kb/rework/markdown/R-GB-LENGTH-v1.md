# Review a NIST gage-block calibration report

Resource `R-GB-LENGTH`, revision 1.

Review a NIST gage-block calibration report

Scope: nist_block_report

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Describes the NIST calibration practice presented in this edition. Record presence alone does not establish accuracy or grade.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: Report completeness. No tolerance grade follows from the length alone.

1. **item-s1** Identify the individual block and its measured length.

   Applies when: nist_block_report

   Input: Block identifier and measured length record.

   Complete when: A length is identified for each block.

   Linked step or source: s1

2. **item-s2** Separate measurement from a grade assignment.

   Applies when: nist_block_report

   Input: Calibration report purpose.

   Complete when: The report is used as a measurement record.

   Linked step or source: s2

indexed_statement: The NIST calibration report gives the measured length for each block without assigning a tolerance grade.

source_limit: Describes the NIST calibration practice presented in this edition. Record presence alone does not establish accuracy or grade.

Source: NIST, The Gage Block Handbook, Monograph 180, publisher copy 820735, 2.2.1, p. 9. https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=820735
