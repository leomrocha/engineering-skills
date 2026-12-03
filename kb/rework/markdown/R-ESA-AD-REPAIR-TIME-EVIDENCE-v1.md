# Repair Time Evidence

Resource `R-ESA-AD-REPAIR-TIME-EVIDENCE`, revision 1.

At design time, a complexity metric can supply indirect evidence about repair time. Direct repair time verification requires observations from operations.

Scope: Historical ESA software architectural design / repair time evidence

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-design-metric** Identify the design metric used as indirect evidence.

   Applies when: Historical ESA software architectural design / repair time evidence

   Input: design_metric

   Complete when: A named case record or value is supplied.

   Linked step or source: s-design-metric

2. **i-is-proxy-distinguished** Check that the design record distinguishes the proxy from observed operating repair time.

   Applies when: Historical ESA software architectural design / repair time evidence

   Input: is_proxy_distinguished

   Complete when: Reviewer observation is affirmative.

   Linked step or source: s-is-proxy-distinguished

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.2 / Maintainability requirements, Maintainability Requirements, printed p. 13. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
