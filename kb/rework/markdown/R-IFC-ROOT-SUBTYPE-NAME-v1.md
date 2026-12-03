# Decide whether an omitted name needs a subtype check

Resource `R-IFC-ROOT-SUBTYPE-NAME`, revision 1.

Decide whether an omitted name needs a subtype check

Scope: IFC 4.3.2.0 rooted object, name omitted; reviewing subtype constraint

Stage: building architecture desk review

Prerequisites: Confirm the source edition, record type and scope.

Exceptions: Only a field-scope review. A synthetic subtype stands for an independently reviewed schema rule. No IFC file conformance or geometry assessment.

Stop: Resolve the missing or conflicting observation before reporting a conclusion.

Output: Source-pinned disposition of the supplied record.

Acceptance: All conditions in the scoped review are met.

1. **item-1** Identify the actual exported subtype.

   Applies when: IFC 4.3.2.0 rooted object, name omitted; reviewing subtype constraint

   Input: subtype

   Complete when: A subtype is recorded.

   Linked step or source: step-1

2. **item-2** Inspect the applicable subtype constraints.

   Applies when: IFC 4.3.2.0 rooted object, name omitted; reviewing subtype constraint

   Input: name_optional_here

   Complete when: The review confirms omission is permitted for this subtype.

   Linked step or source: step-2

Source: buildingSMART International, Industry Foundation Classes, IFC 4.3.2.0 (IFC4X3_ADD2), 5.1.3.44.3 Attributes, Table A, Name and OwnerHistory. https://standards.buildingsmart.org/IFC/RELEASE/IFC4_3/HTML/lexical/IfcRoot.htm
