# Check a controlled document’s status and pending changes at handoff

Resource `R-SPEC-40-REGISTER`, revision 1.

Check a controlled document’s status and pending changes at handoff

Scope: civil controlled-document tracking register review

Stage: civil controlled-document tracking register review

Prerequisites: Review owner for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Correct the tracking record before relying on it.

Output: Retain the recoverable control record with its status and outstanding changes.

Acceptance: Retain the recoverable control record with its status and outstanding changes.

1. **item-owner** Review owner for this case.

   Applies when: civil controlled-document tracking register review

   Input: owner

   Complete when: Record identifies owner.

   Linked step or source: owner

2. **item-version** Review version for this case.

   Applies when: civil controlled-document tracking register review

   Input: version

   Complete when: Record identifies version.

   Linked step or source: version

3. **item-status** Review status for this case.

   Applies when: civil controlled-document tracking register review

   Input: status

   Complete when: Record identifies status.

   Linked step or source: status

4. **item-pending_changes** Review pending changes for this case.

   Applies when: civil controlled-document tracking register review

   Input: pending changes

   Complete when: Record identifies pending changes.

   Linked step or source: pending_changes

interpretation: For each controlled document the guidance records an identifier, owner, revision, status and pending changes so its control record can be retrieved.

source_representation_url: https://www.energy.gov/sites/default/files/2026-04/DOE-STD-1073-2016.pdf

Source: U.S. Department of Energy, Configuration Management, DOE-STD-1073-2016, 5.1, Documents to Be Controlled, p. 5-2, document database fields. https://www.energy.gov/sites/default/files/2026-04/DOE-STD-1073-2016.pdf
