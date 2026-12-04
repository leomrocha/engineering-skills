# Check attribution for Villa Pisani, detta La Rocca (1574)

Resource `R-ARCH-IT-CISA-SCAMOZZI-PISANI-1574-ATTRIBUTION`, revision 1.

Verify attribution and stated metadata for the named Villa Pisani work-list entry.

Scope: museum source-attribution check for Villa Pisani, detta La Rocca (1574), Italy

Stage: architectural-history record intake

Prerequisites: Identify the exact museum work-list record and source locator.

Exceptions: This check is limited to the one Italian-language museum entry named in the source citation and its separate itinerary label. Keep original Italian and the museum's attribution scope.

Stop: Do not extend this catalogue entry to materials, condition or legal status.

Output: Return a citation-pinned museum record; do not infer unsupported architectural properties.

Acceptance: Keep the named Scamozzi work with its exact museum list attribution, Italian source title, listed date and place, and rights/access note.

1. **check-identity** Confirm the exact museum record ID and publisher.

   Applies when: museum source-attribution check for Villa Pisani, detta La Rocca (1574), Italy

   Input: record_identity

   Complete when: The stable record ID and museum issuer match.

   Linked step or source: record_identity

2. **check-title** Preserve the original Italian work title.

   Applies when: museum source-attribution check for Villa Pisani, detta La Rocca (1574), Italy

   Input: source_title

   Complete when: The source title matches the work-list entry.

   Linked step or source: source_title

3. **check-date** Preserve the listed date as a museum record, not as a universal construction date.

   Applies when: museum source-attribution check for Villa Pisani, detta La Rocca (1574), Italy

   Input: listed_date

   Complete when: The listed period matches the cited entry.

   Linked step or source: listed_date

4. **source-place** Preserve the source's place string.

   Applies when: museum source-attribution check for Villa Pisani, detta La Rocca (1574), Italy

   Input: listed_place

   Complete when: The locality string matches the cited entry.

   Linked step or source: listed_place

5. **check-limits** State the catalogue context and limits of what the page supports.

   Applies when: museum source-attribution check for Villa Pisani, detta La Rocca (1574), Italy

   Input: record_limits

   Complete when: Attribution scope and rights/access limits are retained.

   Linked step or source: record_limits

authority: A museum-curated catalog record supports source attribution and discovery only.

limits: The museum itinerary separately says ‘Lonigo, Vicenza’. Keep each published place label as its own source field; do not silently merge or treat either as survey-grade coordinates. A field match does not establish a construction survey, material composition, preservation condition, legal designation, or access.

Source: Centro Internazionale di Studi di Architettura Andrea Palladio (CISA), Palladio Museum, Scopri le architetture di Vincenzo Scamozzi — Elenco opere, Museum web page inspected 2026-12-03; page publication/revision date unknown, Elenco opere > Villa Pisani, detta La Rocca (1574), Bagnolo di Lonigo (VI). https://www.palladiomuseum.org/it/scamozzi/elenco
