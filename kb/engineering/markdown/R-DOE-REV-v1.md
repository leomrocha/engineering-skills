# Review an updated controlled document identifier

Resource `R-DOE-REV`, revision 1.

Review an updated controlled document identifier

Scope: doe_civil_controlled_document_update

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Civil DOE facility or activity with the provision invoked. Check covers revised document identification only.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: All listed checks pass within the stated decision scope.

1. **item-s1** Identify the controlled document and revision.

   Applies when: doe_civil_controlled_document_update

   Input: Document control record.

   Complete when: A unique document identifier and revision number are present.

   Linked step or source: s1

2. **item-s2** Locate the revision date.

   Applies when: doe_civil_controlled_document_update

   Input: Updated document record.

   Complete when: The revision date is recorded.

   Linked step or source: s2

indexed_statement: An updated controlled document has a unique identifier, a revision number and a date.

source_limit: Civil DOE facility or activity with the provision invoked. Check covers revised document identification only.

Source: U.S. Department of Energy, Configuration Management, DOE-STD-1073-2016, 5.0 Document Control, p. 5-1, updated documents. https://www.energy.gov/sites/default/files/2026-04/DOE-STD-1073-2016.pdf
