# Review the basis for a model-fit assessment

Resource `R-SPEC-25-RESIDUALS`, revision 1.

Review the basis for a model-fit assessment

Scope: ordinary continuous-response regression with interpretable residual plots

Stage: ordinary continuous-response regression with interpretable residual plots

Prerequisites: Review residual definition for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Correct the residual definition or obtain a diagnostic review.

Output: Use the recorded residual pattern to investigate model inadequacy.

Acceptance: Use the recorded residual pattern to investigate model inadequacy.

1. **item-residual_definition** Review residual definition for this case.

   Applies when: ordinary continuous-response regression with interpretable residual plots

   Input: residual definition

   Complete when: residual definition agrees with observed minus fitted.

   Linked step or source: residual_definition

2. **item-fit_evidence** Review fit evidence for this case.

   Applies when: ordinary continuous-response regression with interpretable residual plots

   Input: fit evidence

   Complete when: fit evidence agrees with residual pattern reviewed.

   Linked step or source: fit_evidence

3. **item-pattern_finding** Review pattern finding for this case.

   Applies when: ordinary continuous-response regression with interpretable residual plots

   Input: pattern finding

   Complete when: Record identifies pattern finding.

   Linked step or source: pattern_finding

interpretation: For this case compute observed response minus fitted response and inspect residual patterns. A large coefficient of determination alone cannot establish fit.

source_representation_url: https://www.itl.nist.gov/div898/handbook/pmd/section4/pmd44.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 4.4.4, Main Tool: Graphical Residual Analysis; Residuals. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
