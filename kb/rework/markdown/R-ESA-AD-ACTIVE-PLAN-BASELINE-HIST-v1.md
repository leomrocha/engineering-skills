# Monitor current work against its phase plans.

Resource `R-ESA-AD-ACTIVE-PLAN-BASELINE-HIST`, revision 1.

Monitor current work against its phase plans.

Scope: Historical ESA AD phase, active plan baseline

Stage: Historical ESA AD phase, active plan baseline

Prerequisites: Review plans prepared during for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Resolve the phase baseline before reporting progress.

Output: Monitor current work against its phase plans.

Acceptance: Monitor current work against its phase plans.

1. **item-plans_prepared_during** Review plans prepared during for this case.

   Applies when: Historical ESA AD phase, active plan baseline

   Input: plans prepared during

   Complete when: plans prepared during agrees with SR.

   Linked step or source: plans_prepared_during

2. **item-plan_set_in_use** Review plan set in use for this case.

   Applies when: Historical ESA AD phase, active plan baseline

   Input: plan set in use

   Complete when: plan set in use agrees with AD.

   Linked step or source: plan_set_in_use

3. **item-progress_report_ref** Review progress report ref for this case.

   Applies when: Historical ESA AD phase, active plan baseline

   Input: progress report ref

   Complete when: Record identifies progress report ref.

   Linked step or source: progress_report_ref

interpretation: Use the four active AD plans defined in SR. Project management monitors progress and records it periodically.

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §6.1, Introduction, printed p. 61, PDF p. 69. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
