# Check consecutive measurement pairs for serial structure

Resource `R-SPEC-25-LAG`, revision 1.

Check consecutive measurement pairs for serial structure

Scope: lag-one diagnostic for ordered data

Stage: lag-one diagnostic for ordered data

Prerequisites: Review horizontal for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Restore adjacent pairs before interpreting this display.

Output: Identify serial structure before treating observations as independent.

Acceptance: Identify serial structure before treating observations as independent.

1. **item-horizontal** Review horizontal for this case.

   Applies when: lag-one diagnostic for ordered data

   Input: horizontal

   Complete when: horizontal agrees with previous observation.

   Linked step or source: horizontal

2. **item-vertical** Review vertical for this case.

   Applies when: lag-one diagnostic for ordered data

   Input: vertical

   Complete when: vertical agrees with current observation.

   Linked step or source: vertical

3. **item-recorded_pattern** Review recorded pattern for this case.

   Applies when: lag-one diagnostic for ordered data

   Input: recorded pattern

   Complete when: Record identifies recorded pattern.

   Linked step or source: recorded_pattern

interpretation: Plot the previous measurement against the current measurement with the current value on the vertical axis. Structured pairs motivate further analysis of serial dependence.

source_representation_url: https://www.itl.nist.gov/div898/handbook/eda/section3/eda33f.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 1.3.3.15, Definition and Sample Plot. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
