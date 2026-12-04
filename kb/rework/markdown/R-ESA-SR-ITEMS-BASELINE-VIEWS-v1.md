# Distinguish source needs from the developer baseline

Resource `R-ESA-SR-ITEMS-BASELINE-VIEWS`, revision 1.

Distinguish source needs from the developer baseline

Scope: Historical SR BASELINE-VIEWS

Stage: Historical SR BASELINE-VIEWS

Prerequisites: Review source input for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-source_input** Review source input for this case.

   Applies when: Historical SR BASELINE-VIEWS

   Input: source input

   Complete when: source input agrees with URD.

   Linked step or source: source_input

2. **item-project_knowledge** Review project knowledge for this case.

   Applies when: Historical SR BASELINE-VIEWS

   Input: project knowledge

   Complete when: project knowledge agrees with domain expertise.

   Linked step or source: project_knowledge

3. **item-analysis_output** Review analysis output for this case.

   Applies when: Historical SR BASELINE-VIEWS

   Input: analysis output

   Complete when: analysis output agrees with logical model.

   Linked step or source: analysis_output

4. **item-software_baseline** Review software baseline for this case.

   Applies when: Historical SR BASELINE-VIEWS

   Input: software baseline

   Complete when: software baseline agrees with developer view in SRD.

   Linked step or source: software_baseline

5. **item-derived_needs** Review derived needs for this case.

   Applies when: Historical SR BASELINE-VIEWS

   Input: derived needs

   Complete when: derived needs agrees with permitted with justification.

   Linked step or source: derived_needs

interpretation: The developer uses the URD and domain expertise to build a logical model and formulate coherent software requirements. Necessary derived requirements may supplement complete URD coverage.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.1, PDF p. 9. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
