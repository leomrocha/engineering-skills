# Separate successful verification from satisfaction of additional acceptance criteria

Resource `R-SPEC-33-ACCEPT`, revision 1.

Separate successful verification from satisfaction of additional acceptance criteria

Scope: ITS project with an operational trial in its acceptance criteria

Stage: ITS project with an operational trial in its acceptance criteria

Prerequisites: Review verification record for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Keep acceptance open until the project-specific criterion is satisfied.

Output: Submit the evidence to the project acceptance authority.

Acceptance: Submit the evidence to the project acceptance authority.

1. **item-verification_record** Review verification record for this case.

   Applies when: ITS project with an operational trial in its acceptance criteria

   Input: verification record

   Complete when: Record identifies verification record.

   Linked step or source: verification_record

2. **item-trial_criterion** Review trial criterion for this case.

   Applies when: ITS project with an operational trial in its acceptance criteria

   Input: trial criterion

   Complete when: Record identifies trial criterion.

   Linked step or source: trial_criterion

3. **item-additional_criterion_satisfied** Review additional criterion satisfied for this case.

   Applies when: ITS project with an operational trial in its acceptance criteria

   Input: additional criterion satisfied

   Complete when: additional criterion satisfied agrees with True.

   Linked step or source: additional_criterion_satisfied

interpretation: Final acceptance can include conditions beyond system verification, such as an agreed interval of agency operation. Record the project-specific condition and its result.

source_representation_url: https://ops.fhwa.dot.gov/seits/sections/section3/3_3_6.html

Source: FHWA, Systems Engineering for ITS, fourth generation, December 2022, 3.3.6, Define Acceptance Criteria. https://ops.fhwa.dot.gov/seits/sections/section3/3_3_6.html
