# Record the target confidence when choosing the coverage factor

Resource `R-SPEC-26-K-SELECT`, revision 1.

Record the target confidence when choosing the coverage factor

Scope: selection of expanded-uncertainty factor

Stage: selection of expanded-uncertainty factor

Prerequisites: Review intended use for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Reconsider the factor for the intended use.

Output: Report the selected factor with the confidence basis.

Acceptance: Report the selected factor with the confidence basis.

1. **item-intended_use** Review intended use for this case.

   Applies when: selection of expanded-uncertainty factor

   Input: intended use

   Complete when: Record identifies intended use.

   Linked step or source: intended_use

2. **item-target_level** Review target level for this case.

   Applies when: selection of expanded-uncertainty factor

   Input: target level

   Complete when: Record identifies target level.

   Linked step or source: target_level

3. **item-interval_basis** Review interval basis for this case.

   Applies when: selection of expanded-uncertainty factor

   Input: interval basis

   Complete when: Record identifies interval basis.

   Linked step or source: interval_basis

4. **item-basis_supports_factor** Review basis supports factor for this case.

   Applies when: selection of expanded-uncertainty factor

   Input: basis supports factor

   Complete when: basis supports factor agrees with True.

   Linked step or source: basis_supports_factor

interpretation: Choose a coverage factor in light of the required interval confidence and intended use. A conventional factor is insufficient as a justification by itself.

source_representation_url: https://www.bipm.org/documents/20126/2071204/JCGM_100_2008_E.pdf/cb0ef43f-baa5-11cf-3f85-4dcd86f77bd6

Source: JCGM, Evaluation of measurement data — Guide to the expression of uncertainty in measurement, JCGM 100:2008, first edition September 2008, corrected text, 6.3.1, Choosing a coverage factor. https://www.bipm.org/documents/20126/2071204/JCGM_100_2008_E.pdf/cb0ef43f-baa5-11cf-3f85-4dcd86f77bd6
