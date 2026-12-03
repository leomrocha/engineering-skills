# Calculate graph complexity for a single connected component

Resource `R-ESA-AD-ITEMS-CYCLOMATIC`, revision 1.

Calculate graph complexity for a single connected component

Scope: Historical AD CYCLOMATIC

Stage: Historical AD CYCLOMATIC

Prerequisites: Review formula basis for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-formula_basis** Review formula basis for this case.

   Applies when: Historical AD CYCLOMATIC

   Input: formula basis

   Complete when: formula basis agrees with stated prose.

   Linked step or source: formula_basis

2. **item-connected** Confirm that the graph is a single connected component.

   Applies when: Historical AD CYCLOMATIC

   Input: graph scope

   Complete when: Exactly one connected component is in scope.

   Linked step or source: connected

interpretation: The written rule uses flow edges minus statement groups plus two. The example prints 1−2+1=1. Its printed sum is zero; the written rule gives one for that straight path. Retain the discrepancy and use the named prose basis.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), Table 2.3.3.2, row 4, written definition and inconsistent arithmetic example, PDF p. 30. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
