# Select the normalization for a density overlay

Resource `R-SPEC-25-DENSITY`, revision 1.

Select the normalization for a density overlay

Scope: univariate histogram intended for density overlay

Stage: univariate histogram intended for density overlay

Prerequisites: Review measured quantity for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Use area normalization before comparing the bars with a density curve.

Output: Use the density-scaled histogram for the proposed overlay.

Acceptance: Use the density-scaled histogram for the proposed overlay.

1. **item-measured_quantity** Review measured quantity for this case.

   Applies when: univariate histogram intended for density overlay

   Input: measured quantity

   Complete when: Record identifies measured quantity.

   Linked step or source: measured_quantity

2. **item-normalization** Review normalization for this case.

   Applies when: univariate histogram intended for density overlay

   Input: normalization

   Complete when: normalization agrees with count divided by total observations and bin width.

   Linked step or source: normalization

3. **item-normalized_total** Review normalized total for this case.

   Applies when: univariate histogram intended for density overlay

   Input: normalized total

   Complete when: normalized total agrees with area.

   Linked step or source: normalized_total

interpretation: When comparing a histogram to a probability density, normalize each bin by the observation count and bin width, so the area is unity. A sum of bin heights of one identifies a different normalization.

source_representation_url: https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 1.3.3.14, Definition, second normalization method and overlay guidance. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
