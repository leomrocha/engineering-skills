# Check the pre-use agency review handoff

Resource `R-SPEC-38-PROCEDURE`, revision 1.

Check the pre-use agency review handoff

Scope: cable assembly acceptance procedure document review

Stage: cable assembly acceptance procedure document review

Prerequisites: Review procedure revision for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Escalate a late or absent handoff to the procedure owner.

Output: Record the pre-use review handoff.

Acceptance: Record the pre-use review handoff.

1. **item-procedure_revision** Review procedure revision for this case.

   Applies when: cable assembly acceptance procedure document review

   Input: procedure revision

   Complete when: Record identifies procedure revision.

   Linked step or source: procedure_revision

2. **item-agency_handoff** Review agency handoff for this case.

   Applies when: cable assembly acceptance procedure document review

   Input: agency handoff

   Complete when: Record identifies agency handoff.

   Linked step or source: agency_handoff

3. **item-available_before_use** Review available before use for this case.

   Applies when: cable assembly acceptance procedure document review

   Input: available before use

   Complete when: available before use agrees with True.

   Linked step or source: available_before_use

interpretation: Make the acceptance testing procedure available to the procuring agency for review and approval before use.

source_representation_url: https://standards.nasa.gov/sites/default/files/standards/NASA/A/4/nasa-std-87394a_w_change_4_0.pdf

Source: NASA, Workmanship Standard for Crimping, Interconnecting Cables, Harnesses, and Wiring, NASA-STD-8739.4A Change 4, 18.2.2, acceptance testing procedures. https://standards.nasa.gov/sites/default/files/standards/NASA/A/4/nasa-std-87394a_w_change_4_0.pdf
