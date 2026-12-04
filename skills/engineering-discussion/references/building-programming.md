# Building programming

1. A role-only request selects the architect and waits. For an authorized briefing discussion run `python -B scripts/package.py route architect --mode discussion`. For permitted local evidence use the same route with `--mode local-retrieval`. Read the owner’s building use, site, project stage and pending decision.

2. From the installation, send `{"kind":"checklist","term":"building program","snapshot":"building-program-01"}` on stdin to `python -B kb/resources.py discover`. Use `get` for a resource’s exact scope, checklist and source pin. Use `evaluate` with the pinned ID, revision, snapshot, declared scope and actual facts. A building program concerns activities and physical spaces. A request about software components has a different scope and requires a separately applicable procedure.

3. At kickoff use `R-ARCH-WBDG-AUTH` to distinguish the people advising on the brief from the owner deciding it. For site constraints use `R-ARCH-WBDG-SITE`. If an easement or other applicable restriction is unknown, report the missing fact and ask the responsible party for the controlling record. Keep the affected layout decision open.

4. Select the relevant brief, activity, adjacency and budget records by their decision goals. In the published museum birthday-room example, 28 people at 25 ft²/person gives 700 ft². Replay the original inputs and units through `R-ARCH-WBDG-EXHIBIT`. Treat its quantity as a worked example scoped to Exhibit A. Obtain the actual occupancy, activities, conditions and owner criteria for a new building.

5. At the programming-to-design transition use `R-ARCH-WBDG-HANDOFF`. Identify the owner’s authority, program revision, signed disposition and design team handoff. FAIL returns the decision to its owner. UNKNOWN calls for the missing record. A passing field check records readiness for the named handoff. Cite the actual building program revision and source locator.

6. During model exchange, the separately scoped `R-IFC-GID` checks a rooted IFC entity’s identifier record. During commissioning design review, `R-CX-REVIEW` addresses a design-comment disposition. Select those procedures only when the project reaches their stated activity. If an issue-for-review (IFR) gate is requested, obtain the project’s own gate definition and owner. The building programming procedure supplies no general IFR approval check.

For commissioning, use `R-CX-OPR-REVISION` to check acceptance of the identified Owner’s Project Requirements revision by the owner or a delegated representative. Use `R-CX-SEASONAL-DEFER` to check the condition and scheduled follow-up for a seasonal deferral. A successful scheduling check leaves the functional test open until its result is available.

For the published Happy Valley Children’s Museum entry group, replay `R-ARCH-WBDG-ENTRY-GROUP-SUBTOTAL` against the required-area column in Exhibit A, p. 1, rows 1.1–1.5. Vestibule 150, lobby 500, admissions 50, store 420 and store storage 80 total 1,200 net assignable ft². Keep existing areas and the requirements of another museum separate.

For a Canadian building project using the RAIC Canadian Handbook of Practice for Architects, Third Edition, consult chapter 6.1 during predesign. Compare the owner’s need with the existing conditions, document alternatives, and keep the estimate basis separate from the owner’s budget. Report missing alternatives or cost evidence before recommending the owner’s next decision. At schematic design, use chapter 6.2 to review the current program revision, survey and planning basis, assumptions, meeting record, and written client approval. If the program changes, take the affected decision back to the client and retain the previous approval against its original revision. These handbook checks address professional practice. Check jurisdiction-specific statutory requirements using their own sources.

For a comparison with a named historical building, search the inventory by catalogue ID. The French regional inventory records IA42002152 at Mérigneux, Lézigneux, and IA42003356 at La Grange Froide, Magneux-Haute-Rive. Preserve each dossier’s language, location, date or period, materials, source and rights statement. A successful attribution check supports the record citation. A present-day condition assessment or site visit requires independent evidence or permission.

For an English National Heritage List legacy building entry, inspect the Details section and keep its record date and source. If the description omits an interior feature, record its presence as undetermined. An absence claim needs separate evidence. The description alone does not resolve designation extent, site access, or current physical condition.

For an adopted Canadian building-program handoff, compare the current functional program ID and revision with both the written owner approval and the revision sent to the design team. If either revision differs, reopen the affected handoff with the owner. If two approval records conflict, retain both and request a disposition. A successful field comparison confirms the documented handoff only.

For CISA's Vincenzo Scamozzi work list, identify each villa by the listed name, place and date. An exhibition date describes the exhibition; use the work list for the villa's date. For UNESCO property 1321, the publisher’s Brief synthesis associates Cité Frugès with Purism and the Marseille Unité d’habitation with Brutalism. Keep the association attached to its cited component and publisher. A new building needs its own evidence.

For the Canadian Register entry 6727, record the Churchill station construction period, formal recognition date and register listing date as separate events. Cite each date with its label. Request an unobserved date before completing the chronology.

For Völklingen Ironworks, preserve the label on each area. UNESCO gives approximately 6 ha in its description and 7.46 ha in its property metadata. The management section describes conservation inspections. Refer a current structural condition or capacity question to a qualified project inspection with its own evidence.

For Curzon Street Station, use the Science Museum Group parent archive to establish the collection scope and item records for the drawing attribution. CZNST/1 depicts basement walls and CZNST/6 depicts roof trusses and ceiling timbers. Check the item date and signatures on each record. The catalogue date range, access policy and drawing rights are separate fields. Establish as-built dimensions and current condition from independent project evidence.

For an architectural inventory comparison, pin each individual site or item and cite the issuer’s record and locator. Record what the source actually describes, its date and reuse terms. Ask for a field observation when the decision requires current condition. Catalogue descriptions support attribution within their source scope.

Use the HABS collection and Emil Bach House item for the US survey archive and the INAH item for Antigua Hacienda de Copilco in Mexico. For Joya de Cerén and Chavín, preserve the site-specific settlement and fabric descriptions. At Mona Great House, attach 1681 to the establishment of the estate. The house construction date requires its own evidence. Keep the jurisdiction, record issuer and item identifier attached to each result.
