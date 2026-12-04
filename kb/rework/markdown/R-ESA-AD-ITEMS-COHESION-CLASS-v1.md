# Classify the cohesion a component actually exhibits

Resource `R-ESA-AD-ITEMS-COHESION-CLASS`, revision 1.

Classify the cohesion a component actually exhibits

Scope: Historical AD COHESION-CLASS

Stage: Historical AD COHESION-CLASS

Prerequisites: Review one task for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-one_task** Review one task for this case.

   Applies when: Historical AD COHESION-CLASS

   Input: one task

   Complete when: one task agrees with functional.

   Linked step or source: one_task

2. **item-output_to_next** Review output to next for this case.

   Applies when: Historical AD COHESION-CLASS

   Input: output to next

   Complete when: output to next agrees with sequential.

   Linked step or source: output_to_next

3. **item-shared_input** Review shared input for this case.

   Applies when: Historical AD COHESION-CLASS

   Input: shared input

   Complete when: shared input agrees with communicational.

   Linked step or source: shared_input

4. **item-execution_order** Review execution order for this case.

   Applies when: Historical AD COHESION-CLASS

   Input: execution order

   Complete when: execution order agrees with procedural.

   Linked step or source: execution_order

5. **item-same_time** Review same time for this case.

   Applies when: Historical AD COHESION-CLASS

   Input: same time

   Complete when: same time agrees with temporal.

   Linked step or source: same_time

6. **item-same_class_of_operations** Review same class of operations for this case.

   Applies when: Historical AD COHESION-CLASS

   Input: same class of operations

   Complete when: same class of operations agrees with logical.

   Linked step or source: same_class_of_operations

7. **item-unrelated** Review unrelated for this case.

   Applies when: Historical AD COHESION-CLASS

   Input: unrelated

   Complete when: unrelated agrees with coincidental.

   Linked step or source: unrelated

interpretation: A single task, chained outputs, shared data, sequence of operations, common execution time, similar service classes and unrelated functions represent distinct historical categories. Classification alone is not an automatic product acceptance criterion.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §2.3.3.1.1, PDF p. 25. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
