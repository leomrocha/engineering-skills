# Engineering skills implementation plan

## Scope and ownership

This checkout holds the [persona catalogue](profiles/README.md), role definitions and specialist contracts. Generic CAD operations belong to [3dmodeling](../3dmodeling/skills/README.md). CAD asset records belong to [cad-models](../cad-models/README.md). Proposed sibling repositories are engineering-simulation for solver software and engineering-knowledge for evidence storage and retrieval. This repository owns the professional procedures that call those capabilities. A separate product catalogue becomes relevant if the project takes ownership of physical product identifiers across CAD, simulation, documentation and test records.

## Implementation sequence

The foundation consists of the repository instructions, license, catalogue, profiles and links to existing skills. The checkboxes below track future implementation. Each item names the deliverable and its completion check.

1. [ ] **Package structure and ownership.** Establish versioned locations and dependency contracts for profiles, shared skills, engineering rules and external providers. Define machine-local configuration for checkout, project and collection paths. Check that a portable package resolves its dependencies on a second installation.
2. [ ] **Persona installation and selection.** Package mechanical engineering first, followed by architecture, civil engineering and structural engineering. Apply the format to the remaining eight profiles. Implement listing, selection, active-role inspection and switching. Check that loading a role alone acknowledges it and waits.
3. [ ] **Skill catalogue and modes.** Specify activation, dependencies, inputs, outputs, checks and failure behavior. Begin with discussion, online research and local retrieval. Register knowledge construction, calculation, CAD, simulation and review as implemented. Check that selecting discussion loads only the resources required to answer.
4. [ ] **Research clerk and evidence records.** Retrieve local evidence and conduct authorized online research. Capture the finding, variant, revision, conditions, units, passage, original locator and permitted uses. Verify that another reader can reopen the source and reproduce the extraction.
5. [ ] **Discipline procedures.** Implement mechanical concept development, calculations, interface design, test planning and fault investigation. Extend to architectural briefs and layouts, civil network and site studies, structural design and assessment, electrical supply and protection, electronics design and measurement, and building construction sequencing. Exercise each procedure on a work product with a discipline-specific check.
6. [ ] **Verified improvement.** Capture a case, identify its owning component, apply a targeted improvement, replay the original case and check preserved behavior. Record changed files, revisions and passing checks for each released improvement. Use the [OCS component completion procedure](../3dmodeling/skills/cad-ocs-engineering/references/component-completion.md) as a reference.
7. [ ] **CAD integration.** Route asset lookup to the catalogue and modeling work to existing CAD skills. Define geometry, units, frames, interface identities and revision handoffs. Check the purpose-critical features after reopening the delivered model. [Existing skills](README.md)
8. [ ] **Simulation studies and adapters.** Define the prediction, assumptions, boundary conditions, material data, numerical settings and validation evidence here. Develop adapters and benchmark cases in engineering-simulation. Cover finite elements, multibody dynamics including MuJoCo, flow and heat transfer, particles, thermodynamics, building performance and coupled systems. Verify each released adapter against a reference result and state the conditions of physical validation separately.
9. [ ] **Simulator programming and MCP development.** Specify governing equations, numerical methods, reference cases and caller requirements. Implement solver code and MCP operations in their owning technical repository. Check unit-aware inputs, result retrieval, cancellation, interruption recovery and reported failure through the normal interface.
10. [ ] **Local knowledge collections.** Define the curator workflow here. Implement immutable source revisions, passage identities, deduplication, corrections, collection permissions and rebuildable indexes in engineering-knowledge. Check that prior reports still resolve their exact evidence after a new revision arrives.
11. [ ] **Retrieval and knowledge graph.** Support exact identifiers, semantic vector search and evidence-backed graph relationships. Verify both passage retrieval and dependency tracing from a superseded source to affected design revisions.
12. [ ] **Repeatable procedures and rules.** Version engineering methods, conversions, limits, exceptions, rounding and provenance. Save research snapshots, filters and ordered passages. Replay calculations and rules with fixed inputs and reconstruct the evidence used for professional judgments.
13. [ ] **Standards and legal applicability.** Record issuer, edition, national adoption, annex, jurisdiction, effective date and permitted use. Link each assessment to the applicable provision, design revision, evidence and review result. Check exceptions, boundary values and the effect of an edition change.
14. [ ] **Multidisciplinary coordination.** Implement bounded assignments, dependency order, artifact revisions, specialist handoffs, disagreement resolution and independent review for one agent or several. Verify an end-to-end job preserves units, frames, source identity and revision throughout.
15. [ ] **Integrated release.** Publish a local release manifest for compatible profiles, procedures, schemas, adapters and rules. Verify installation, selective loading, collection rebuilds, CAD and simulation handoffs, revision replay and interrupted-job recovery on a second local installation.

## Release milestones

| Items | Demonstrated capability |
|---|---|
| 1–4 | Install and select a persona, conduct bounded research and recover the evidence. |
| 5–9 | Produce checked engineering work products with reusable CAD and simulation operations. |
| 10–13 | Retrieve engineering knowledge locally, replay rules and trace a compliance finding. |
| 14–15 | Reproduce a coordinated engineering workflow from a versioned distribution. |
