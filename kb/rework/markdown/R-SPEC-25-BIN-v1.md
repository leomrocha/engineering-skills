# Reconcile a displayed bin density with the observed count

Resource `R-SPEC-25-BIN`, revision 1.

Reconcile a displayed bin density with the observed count

Scope: density-scaled histogram bin with a length axis in mm

Stage: density-scaled histogram bin with a length axis in mm

Prerequisites: Review recovered count for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Check whether the plot instead reports relative frequency and ensure bin width has been accounted for.

Output: Retain the density normalization and the counted bin.

Acceptance: Retain the density normalization and the counted bin.

1. **item-recovered_count** Review recovered count for this case.

   Applies when: density-scaled histogram bin with a length axis in mm

   Input: recovered count

   Complete when: recovered count agrees with observed count.

   Linked step or source: recovered_count

interpretation: For a density-normalized bin, its height times its width times the number of observations recovers the bin count. A relative-frequency height instead omits the width factor.

source_representation_url: https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 1.3.3.14, Definition, normalization method 2. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
