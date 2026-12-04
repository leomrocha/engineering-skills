# Choose the appropriate architectural view for the reviewer

Resource `R-ESA-AD-ITEMS-CHOOSING-VIEWS`, revision 1.

Choose the appropriate architectural view for the reviewer

Scope: Historical AD CHOOSING-VIEWS

Stage: Historical AD CHOOSING-VIEWS

Prerequisites: Review allocate work for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-allocate_work** Review allocate work for this case.

   Applies when: Historical AD CHOOSING-VIEWS

   Input: allocate work

   Complete when: allocate work agrees with decomposition view.

   Linked step or source: allocate_work

2. **item-schedule_dependencies** Review schedule dependencies for this case.

   Applies when: Historical AD CHOOSING-VIEWS

   Input: schedule dependencies

   Complete when: schedule dependencies agrees with dependency view.

   Linked step or source: schedule_dependencies

3. **item-assess_change_impact** Review assess change impact for this case.

   Applies when: Historical AD CHOOSING-VIEWS

   Input: assess change impact

   Complete when: assess change impact agrees with dependency view.

   Linked step or source: assess_change_impact

4. **item-use_component** Review use component for this case.

   Applies when: Historical AD CHOOSING-VIEWS

   Input: use component

   Complete when: use component agrees with interface view.

   Linked step or source: use_component

interpretation: Decomposition helps allocate work packages. Dependencies support scheduling and change-impact review. Interface views explain how designers and testers use components.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §5.6.4.2, PDF p. 62–63. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
