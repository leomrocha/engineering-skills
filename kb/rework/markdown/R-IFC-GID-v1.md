# Review the identity field on a rooted IFC entity

Resource `R-IFC-GID`, revision 1.

Review the identity field on a rooted IFC entity

Scope: ifc_rooted_entity

Stage: record review

Prerequisites: Identify the record, edition and applicable scope.

Exceptions: Rooted entities only. Presence of an identifier does not establish uniqueness.

Stop: Keep the decision open for missing or conflicting evidence.

Output: Disposition with facts, outstanding checks and pinned citation.

Acceptance: All listed checks pass within the stated decision scope.

1. **item-s1** Determine whether the entity belongs to the IfcRoot hierarchy.

   Applies when: ifc_rooted_entity

   Input: IFC schema and entity declaration.

   Complete when: Entity falls within the rooted hierarchy.

   Linked step or source: s1

2. **item-s2** Inspect the GlobalId attribute.

   Applies when: ifc_rooted_entity

   Input: Exchanged entity record.

   Complete when: A GlobalId of the specified type is recorded.

   Linked step or source: s2

indexed_statement: A rooted IFC entity carries GlobalId of type IfcGloballyUniqueId to identify it globally.

source_limit: Rooted entities only. Presence of an identifier does not establish uniqueness.

Source: buildingSMART International, Industry Foundation Classes, IFC 4.3.2.0 (IFC4X3_ADD2), 5.1.3.44.3 Attributes, Table 5.1.3.44.A, GlobalId. https://standards.buildingsmart.org/IFC/RELEASE/IFC4_3/HTML/lexical/IfcRoot.htm
