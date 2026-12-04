# Review the missing safety requirement at design time

Resource `R-ESA-AD-ITEMS-OMITTED-SAFETY`, revision 1.

Review the missing safety requirement at design time

Scope: Historical AD OMITTED-SAFETY

Stage: Historical AD OMITTED-SAFETY

Prerequisites: Review scope for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-scope** Review scope for this case.

   Applies when: Historical AD OMITTED-SAFETY

   Input: scope

   Complete when: scope agrees with normal and failed states.

   Linked step or source: scope

2. **item-omitted_requirement** Review omitted requirement for this case.

   Applies when: Historical AD OMITTED-SAFETY

   Input: omitted requirement

   Complete when: omitted requirement agrees with alert management.

   Linked step or source: omitted_requirement

3. **item-responsibility** Review responsibility for this case.

   Applies when: Historical AD OMITTED-SAFETY

   Input: responsibility

   Complete when: responsibility agrees with analysts and designers.

   Linked step or source: responsibility

interpretation: Safety review covers normal operations and response to failure. Escalate a missing safety requirement to management; analysts and designers share responsibility for addressing it.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §2.3.2.13, PDF p. 22. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
