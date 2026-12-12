# Check the report-back path after receiving a worker concern

Resource `R-SPEC-39-FEEDBACK`, revision 1.

Check the report-back path after receiving a worker concern

Scope: worker concern follow-up communication review

Stage: worker concern follow-up communication review

Prerequisites: Review concern ref for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Seek worker input and report back through the appropriate channel.

Output: Retain the feedback and worker input with the action record.

Acceptance: Retain the feedback and worker input with the action record.

1. **item-concern_ref** Review concern ref for this case.

   Applies when: worker concern follow-up communication review

   Input: concern ref

   Complete when: Record identifies concern ref.

   Linked step or source: concern_ref

2. **item-action_ref** Review action ref for this case.

   Applies when: worker concern follow-up communication review

   Input: action ref

   Complete when: Record identifies action ref.

   Linked step or source: action_ref

3. **item-worker_feedback_ref** Review worker feedback ref for this case.

   Applies when: worker concern follow-up communication review

   Input: worker feedback ref

   Complete when: Record identifies worker feedback ref.

   Linked step or source: worker_feedback_ref

4. **item-worker_input_sought** Review worker input sought for this case.

   Applies when: worker concern follow-up communication review

   Input: worker input sought

   Complete when: worker input sought agrees with True.

   Linked step or source: worker_input_sought

interpretation: Provide workers regular feedback about actions taken on their reports and involve them in identifying solutions.

source_representation_url: https://www.osha.gov/sites/default/files/publications/OSHA3885.pdf

Source: OSHA, Recommended Practices for Safety and Health Programs, OSHA 3885, October 2016, Worker Participation, Action item 2, How to accomplish it, feedback and worker involvement bullets. https://www.osha.gov/sites/default/files/publications/OSHA3885.pdf
