# Repair Time Evidence

Resource `R-ESA-AD-REPAIR-TIME-EVIDENCE`, revision 2.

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

correction_scope: Encoding locator corrected against issuer PDF. Source edition unchanged.

official_pdf_page: 21

official_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), § 2.3.2.12, Maintainability Requirements, printed 13, PDF p. 21. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
