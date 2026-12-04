# Place interface data at the right design stage

Resource `R-ESA-AD-ITEMS-DATA-DEPTH`, revision 1.

Place interface data at the right design stage

Scope: Historical AD DATA-DEPTH

Stage: Historical AD DATA-DEPTH

Prerequisites: Review major shared file for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-major_shared_file** Review major shared file for this case.

   Applies when: Historical AD DATA-DEPTH

   Input: major shared file

   Complete when: major shared file agrees with architectural definition.

   Linked step or source: major_shared_file

2. **item-component_internal_data** Review component internal data for this case.

   Applies when: Historical AD DATA-DEPTH

   Input: component internal data

   Complete when: component internal data agrees with detailed design.

   Linked step or source: component_internal_data

3. **item-interface_element_properties** Review interface element properties for this case.

   Applies when: Historical AD DATA-DEPTH

   Input: interface element properties

   Complete when: interface element properties agrees with range initial value type and relationships.

   Linked step or source: interface_element_properties

interpretation: Specify data crossing major component boundaries in architecture. Postpone the detailed specification of data internal to a major component to detailed design. Retain ranges, initial values and relationships for interface data.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §5.6.5.1.10–5.6.7, PDF p. 67. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
