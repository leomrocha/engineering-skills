# Review operator and inspector evidence against the current approved document set

Resource `R-SPEC-38-QA-DOC`, revision 1.

Review operator and inspector evidence against the current approved document set

Scope: workmanship QA desk review of personnel documentation

Stage: workmanship QA desk review of personnel documentation

Prerequisites: Review approved revision for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Request the current document or missing role evidence.

Output: Record the availability of current certification evidence for both roles.

Acceptance: Record the availability of current certification evidence for both roles.

1. **item-approved_revision** Review approved revision for this case.

   Applies when: workmanship QA desk review of personnel documentation

   Input: approved revision

   Complete when: Record identifies approved revision.

   Linked step or source: approved_revision

2. **item-operator_evidence** Review operator evidence for this case.

   Applies when: workmanship QA desk review of personnel documentation

   Input: operator evidence

   Complete when: Record identifies operator evidence.

   Linked step or source: operator_evidence

3. **item-inspector_evidence** Review inspector evidence for this case.

   Applies when: workmanship QA desk review of personnel documentation

   Input: inspector evidence

   Complete when: Record identifies inspector evidence.

   Linked step or source: inspector_evidence

4. **item-documentation_current** Review documentation current for this case.

   Applies when: workmanship QA desk review of personnel documentation

   Input: documentation current

   Complete when: documentation current agrees with True.

   Linked step or source: documentation_current

interpretation: QA checks current approved documentation. Required records include certification evidence for operators and inspectors.

source_representation_url: https://standards.nasa.gov/sites/default/files/standards/NASA/A/4/nasa-std-87394a_w_change_4_0.pdf

Source: NASA, Workmanship Standard for Crimping, Interconnecting Cables, Harnesses, and Wiring, NASA-STD-8739.4A Change 4, 20.2.1 and 20.2.2(b), Quality Assurance Provisions. https://standards.nasa.gov/sites/default/files/standards/NASA/A/4/nasa-std-87394a_w_change_4_0.pdf
