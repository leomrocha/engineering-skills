# Architecture Trace

Resource `R-ESA-AD-ARCHITECTURE-TRACE`, revision 1.

The example trace matrix connects software requirement identifiers to architectural design identifiers.

Scope: Historical ESA software architectural design / architecture trace

Stage: architectural design

Prerequisites: The project explicitly selected this historical workflow.

Acceptance: All listed case observations agree with the selected review criteria.

1. **i-software-requirement-id** Locate the software requirement.

   Applies when: Historical ESA software architectural design / architecture trace

   Input: software_requirement_id

   Complete when: A named case record or value is supplied.

   Linked step or source: s-software-requirement-id

2. **i-architecture-element-id** Locate its corresponding design entry.

   Applies when: Historical ESA software architectural design / architecture trace

   Input: architecture_element_id

   Complete when: A named case record or value is supplied.

   Linked step or source: s-architecture-element-id

authority: Historical ESA guidance. A reviewer supplies observations and makes the decision.

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), APPENDIX D, Requirements Traceability Matrix, printed p. D-1. https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
