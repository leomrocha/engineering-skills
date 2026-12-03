# Classify observations against the seven historical design metrics

Resource `R-ESA-AD-ITEMS-METRIC`, revision 1.

Classify observations against the seven historical design metrics

Scope: Historical AD METRIC

Stage: Historical AD METRIC

Prerequisites: Review entries exits for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-entries_exits** Review entries exits for this case.

   Applies when: Historical AD METRIC

   Input: entries exits

   Complete when: entries exits agrees with entry and exit points.

   Linked step or source: entries_exits

2. **item-software_science** Review software science for this case.

   Applies when: Historical AD METRIC

   Input: software science

   Complete when: software science agrees with operators and operands.

   Linked step or source: software_science

3. **item-graph_metric** Review graph metric for this case.

   Applies when: Historical AD METRIC

   Input: graph metric

   Complete when: graph metric agrees with components interfaces and resources.

   Linked step or source: graph_metric

4. **item-cyclomatic** Review cyclomatic for this case.

   Applies when: Historical AD METRIC

   Input: cyclomatic

   Complete when: cyclomatic agrees with flow edges minus groups plus two.

   Linked step or source: cyclomatic

5. **item-minimal_unit_cases** Review minimal unit cases for this case.

   Applies when: Historical AD METRIC

   Input: minimal unit cases

   Complete when: minimal unit cases agrees with independent paths.

   Linked step or source: minimal_unit_cases

6. **item-design_structure** Review design structure for this case.

   Applies when: Historical AD METRIC

   Input: design structure

   Complete when: design structure agrees with hierarchy dependencies and access profile.

   Linked step or source: design_structure

7. **item-data_flow** Review data flow for this case.

   Applies when: Historical AD METRIC

   Input: data flow

   Complete when: data flow agrees with length fan-in and fan-out.

   Linked step or source: data_flow

interpretation: Review the observed quantity before comparing a complexity measure. Independent path counts, data-flow counts and complexity inferred from architecture describe different properties.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §2.3.3.2, Table 2.3.3.2, PDF p. 30. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
