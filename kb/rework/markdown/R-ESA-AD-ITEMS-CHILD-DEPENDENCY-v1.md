# Distinguish subordination from execution constraints

Resource `R-ESA-AD-ITEMS-CHILD-DEPENDENCY`, revision 1.

Distinguish subordination from execution constraints

Scope: Historical AD CHILD-DEPENDENCY

Stage: Historical AD CHILD-DEPENDENCY

Prerequisites: Review subordinates for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-subordinates** Review subordinates for this case.

   Applies when: Historical AD CHILD-DEPENDENCY

   Input: subordinates

   Complete when: subordinates agrees with immediate children.

   Linked step or source: subordinates

2. **item-prerequisite** Review prerequisite for this case.

   Applies when: Historical AD CHILD-DEPENDENCY

   Input: prerequisite

   Complete when: prerequisite agrees with dependency.

   Linked step or source: prerequisite

3. **item-concurrent_exclusion** Review concurrent exclusion for this case.

   Applies when: Historical AD CHILD-DEPENDENCY

   Input: concurrent exclusion

   Complete when: concurrent exclusion agrees with dependency.

   Linked step or source: concurrent_exclusion

4. **item-required_successor** Review required successor for this case.

   Applies when: Historical AD CHILD-DEPENDENCY

   Input: required successor

   Complete when: required successor agrees with dependency.

   Linked step or source: required_successor

interpretation: List immediate children as subordinates. Record prerequisites, exclusions and required successors as component dependencies.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §5.6.5.1.4–5.6.5.1.5, PDF p. 65. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
