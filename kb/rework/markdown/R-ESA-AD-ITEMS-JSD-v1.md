# Map JSD activities to the historical phases

Resource `R-ESA-AD-ITEMS-JSD`, revision 1.

Map JSD activities to the historical phases

Scope: Historical AD JSD

Stage: Historical AD JSD

Prerequisites: Review model reality for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-model_reality** Review model reality for this case.

   Applies when: Historical AD JSD

   Input: model reality

   Complete when: model reality agrees with SR.

   Linked step or source: model_reality

2. **item-specify_functions** Review specify functions for this case.

   Applies when: Historical AD JSD

   Input: specify functions

   Complete when: specify functions agrees with SR.

   Linked step or source: specify_functions

3. **item-map_processes_to_processors** Review map processes to processors for this case.

   Applies when: Historical AD JSD

   Input: map processes to processors

   Complete when: map processes to processors agrees with AD.

   Linked step or source: map_processes_to_processors

4. **item-transform_processes** Review transform processes for this case.

   Applies when: Historical AD JSD

   Input: transform processes

   Complete when: transform processes agrees with AD.

   Linked step or source: transform_processes

5. **item-devise_scheduler** Review devise scheduler for this case.

   Applies when: Historical AD JSD

   Input: devise scheduler

   Complete when: devise scheduler agrees with AD.

   Linked step or source: devise_scheduler

6. **item-define_database** Review define database for this case.

   Applies when: Historical AD JSD

   Input: define database

   Complete when: define database agrees with DD.

   Linked step or source: define_database

interpretation: The mapping separates requirements-level modeling from process allocation and scheduling in architectural design and database definition during detailed design.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §3.4, Table 3.4, PDF p. 53. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
