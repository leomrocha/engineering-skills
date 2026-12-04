# Check HABS collection context and rights scope

Resource `R-ARCH-US-HABS-COLLECTION-CONTEXT`, revision 1.

Check whether a U.S. historic building document is being selected and cited within HABS program scope.

Scope: U.S. federal HABS collection context and rights screening

Stage: building-history source intake

Prerequisites: Identify the applicable HABS/HAER/HALS program and item source.

Exceptions: Use only for HABS/HAER/HALS materials and the stated U.S. collection scope. Separate item-level restrictions apply.

Stop: Do not infer completeness, item access, image clearance or engineering adequacy from the general collection page.

Output: Return the federal collection source with scope, source type and rights/access caveats.

Acceptance: Use the HABS record as a U.S. documentation source with its exact site ID, provenance, rights and evidence limits.

1. **check-program** Record the federal program's U.S. scope and the NPS source.

   Applies when: U.S. federal HABS collection context and rights screening

   Input: program_scope

   Complete when: The collection is not represented as a complete national inventory.

   Linked step or source: program_scope

2. **check-documentation** Record the kinds of documentation and their access limits.

   Applies when: U.S. federal HABS collection context and rights screening

   Input: documentation_types

   Complete when: Drawings, photographs, descriptive data and field notes are distinguished.

   Linked step or source: documentation_types

3. **check-rights** Preserve the NPS rights statement and item-level restrictions.

   Applies when: U.S. federal HABS collection context and rights screening

   Input: collection_rights

   Complete when: Public-domain statement is scoped to program-created material; third-party rights remain checked separately.

   Linked step or source: collection_rights

4. **check-access** Record limits for missing or in-person-only materials.

   Applies when: U.S. federal HABS collection context and rights screening

   Input: access_limit

   Complete when: The user knows some field notes require in-person access.

   Linked step or source: access_limit

authority: NPS describes the federal documentation program and collection. LOC holds the collection.

limits: This is a discovery and record-scope check. It does not certify U.S. building coverage or site condition.

Source: U.S. National Park Service, Heritage Documentation Programs, HABS/HAER/HALS Collection, Collection webpage last updated 2026-12-01; active collection observed 2026-12-03, HABS/HAER/HALS Collection; Search the Collection; In-Person Research; Last updated. https://www.nps.gov/subjects/heritagedocumentation/collection.htm
