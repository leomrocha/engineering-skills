# Decide whether to establish the chart baseline

Resource `R-SPEC-25-CHECK-BASE`, revision 1.

Decide whether to establish the chart baseline

Scope: accepted value for an individual check-standard chart

Stage: accepted value for an individual check-standard chart

Prerequisites: Review historical check standard count for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Defer establishment of the baseline.

Output: Record the accepted baseline for this check standard.

Acceptance: Record the accepted baseline for this check standard.

1. **item-historical_check_standard_count** Review historical check standard count for this case.

   Applies when: accepted value for an individual check-standard chart

   Input: historical check standard count

   Complete when: historical check standard count is at least 100.

   Linked step or source: historical_check_standard_count

2. **item-baseline_statistic** Review baseline statistic for this case.

   Applies when: accepted value for an individual check-standard chart

   Input: baseline statistic

   Complete when: baseline statistic agrees with historical mean.

   Linked step or source: baseline_statistic

interpretation: Use the historical mean of at least 100 observations of this check standard to establish its accepted value. Repeated short-term readings do not establish long-term process variability.

source_representation_url: https://www.itl.nist.gov/div898/handbook/mpc/section2/mpc221.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 2.2.2.1, Baseline is the average from historical data. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
