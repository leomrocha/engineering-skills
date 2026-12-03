# Check the approved-change information supplied with a controlled copy

Resource `R-SPEC-40-PENDING`, revision 1.

Check the approved-change information supplied with a controlled copy

Scope: civil document request with outstanding approved changes

Stage: civil document request with outstanding approved changes

Prerequisites: Review controlled revision for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Include the approved outstanding change information before relying on the copy.

Output: Issue the requested revision with the identified change status.

Acceptance: Issue the requested revision with the identified change status.

1. **item-controlled_revision** Review controlled revision for this case.

   Applies when: civil document request with outstanding approved changes

   Input: controlled revision

   Complete when: Record identifies controlled revision.

   Linked step or source: controlled_revision

2. **item-pending_change** Review pending change for this case.

   Applies when: civil document request with outstanding approved changes

   Input: pending change

   Complete when: Record identifies pending change.

   Linked step or source: pending_change

3. **item-user_informed** Review user informed for this case.

   Applies when: civil document request with outstanding approved changes

   Input: user informed

   Complete when: user informed agrees with True.

   Linked step or source: user_informed

interpretation: Procedures should ensure users requesting a controlled document receive information about outstanding approved changes. The document revision by itself may omit such pending changes.

source_representation_url: https://www.energy.gov/sites/default/files/2026-04/DOE-STD-1073-2016.pdf

Source: U.S. Department of Energy, Configuration Management, DOE-STD-1073-2016, 5.3 Timeliness, p. 5-3, outstanding approved changes. https://www.energy.gov/sites/default/files/2026-04/DOE-STD-1073-2016.pdf
