# Test Interface

Resource `R-ESA-AD-TEST-INTERFACE`, revision 1.

When a verification setup uses external test software, include the interface between the system and that software in design review.

Scope: Historical ESA software architectural design / test interface

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-test-facility** Identify the test facility in the case record.

   Applies when: Historical ESA software architectural design / test interface

   Input: test_facility

   Complete when: A named case record or value is supplied.

   Linked step or source: s-test-facility

2. **i-external-software-interface** Identify the external software interface in the case record.

   Applies when: Historical ESA software architectural design / test interface

   Input: external_software_interface

   Complete when: A named case record or value is supplied.

   Linked step or source: s-external-software-interface

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), 2.3.2 / Verification requirements, Verification Requirements, printed p. 10. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
