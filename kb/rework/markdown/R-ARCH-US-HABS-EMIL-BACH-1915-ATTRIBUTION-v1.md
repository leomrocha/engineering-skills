# Check provenance for the Emil Bach House HABS record

Resource `R-ARCH-US-HABS-EMIL-BACH-1915-ATTRIBUTION`, revision 1.

Check attribution and scope for one HABS historic building record before using its drawings or history.

Scope: HABS documentation record for Emil Bach House, Chicago, Illinois, United States

Stage: architectural-history record intake

Prerequisites: Identify the LOC item record and HABS survey number.

Exceptions: This record is for one named property in Chicago. It does not represent all U.S. residential architecture or establish community/cultural attribution beyond its catalog fields.

Stop: Do not infer current structural safety, construction detail or material properties from the catalog metadata alone.

Output: Return only the citation-pinned HABS record; request current survey evidence for engineering decisions.

Acceptance: Return the named HABS catalog record with the survey identifier, documentation types, rights note, and limits of historical drawings.

1. **check-identity** Pin the LOC control number, HABS survey number and address.

   Applies when: HABS documentation record for Emil Bach House, Chicago, Illinois, United States

   Input: record_identity

   Complete when: The named house and record identifiers match.

   Linked step or source: record_identity

2. **check-dates** Keep building construction date separate from documentation date.

   Applies when: HABS documentation record for Emil Bach House, Chicago, Illinois, United States

   Input: dates

   Complete when: 1915 construction and post-1933 survey compilation remain distinct.

   Linked step or source: dates

3. **check-medium** Record the drawing, photo and data-page counts.

   Applies when: HABS documentation record for Emil Bach House, Chicago, Illinois, United States

   Input: documentation_count

   Complete when: Counts match the HABS item metadata.

   Linked step or source: documentation_count

4. **check-subject** Treat the subject heading as an index term, not a specification.

   Applies when: HABS documentation record for Emil Bach House, Chicago, Illinois, United States

   Input: material_scope

   Complete when: Brick-building subject heading is not used as a detailed material record.

   Linked step or source: material_scope

5. **check-limits** Preserve the item rights advisory and the limit on structural conclusions.

   Applies when: HABS documentation record for Emil Bach House, Chicago, Illinois, United States

   Input: record_limit

   Complete when: Historical drawings are not reported as current condition or capacity evidence.

   Linked step or source: record_limit

6. **check-item-rights** Check rights at the item level before reusing images or copied material.

   Applies when: HABS documentation record for Emil Bach House, Chicago, Illinois, United States

   Input: item_rights

   Complete when: LOC advisory is preserved and third-party material is separately checked.

   Linked step or source: item_rights

7. **check-engineering-scope** Separate historical documentation from current engineering evidence.

   Applies when: HABS documentation record for Emil Bach House, Chicago, Illinois, United States

   Input: engineering_claim

   Complete when: No current condition, material-property or capacity conclusion is attributed to the catalog record.

   Linked step or source: engineering_claim

authority: Library of Congress item metadata and NPS collection guidance support record identity, documentation type and rights limits only.

limits: No house plans, photos or field notes were loaded or evaluated. A field check does not verify the location or current fabric.

Source: Library of Congress, Prints and Photographs Division; HABS creator record, Emil Bach House, 7415 North Sheridan Road, Chicago, Cook County, IL, LOC catalog record accessed by official search result 2026-12-03; record revision date unknown, LOC catalog record il0088 > About this Item; Notes; Medium; Rights Advisory. https://www.loc.gov/pictures/item/il0088/
