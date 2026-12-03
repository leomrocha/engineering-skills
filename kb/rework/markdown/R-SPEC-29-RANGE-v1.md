# Check the endpoints and unit of a range label

Resource `R-SPEC-29-RANGE`, revision 1.

Check the endpoints and unit of a range label

Scope: historical SP 811 review of a parenthesized range with one unit

Stage: historical SP 811 review of a parenthesized range with one unit

Prerequisites: Review connector for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Rewrite the label so the unit and endpoints are unambiguous.

Output: Both endpoints share the stated unit in the cited range convention.

Acceptance: Both endpoints share the stated unit in the cited range convention.

1. **item-connector** Review connector for this case.

   Applies when: historical SP 811 review of a parenthesized range with one unit

   Input: connector

   Complete when: connector agrees with to.

   Linked step or source: connector

2. **item-parentheses_group_endpoints** Review parentheses group endpoints for this case.

   Applies when: historical SP 811 review of a parenthesized range with one unit

   Input: parentheses group endpoints

   Complete when: parentheses group endpoints agrees with True.

   Linked step or source: parentheses_group_endpoints

3. **item-shared_unit** Review shared unit for this case.

   Applies when: historical SP 811 review of a parenthesized range with one unit

   Input: shared unit

   Complete when: Record identifies shared unit.

   Linked step or source: shared_unit

interpretation: The guide favors the word “to” for ranges and requires unambiguous unit associations. Its example permits the shared unit after a parenthesized range.

source_representation_url: https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication811e2008.pdf

Source: NIST, Guide for the Use of the International System of Units (SI), SP 811, March 2008 edition, November 2008 second printing, 7.7, p. 18, Clarity in writing values of quantities, range examples. https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication811e2008.pdf
