# Building programming

1. A role-only request selects the architect and waits. For an authorized briefing discussion run `python -B scripts/package.py route architect --mode discussion`. For permitted local evidence use the same route with `--mode local-retrieval`. Read the owner’s building use, site, project stage and pending decision.

2. From the installation, send `{"kind":"checklist","term":"building program","snapshot":"building-program-01"}` on stdin to `python -B kb/resources.py discover`. Use `get` for a resource’s exact scope, checklist and source pin. Use `evaluate` with the pinned ID, revision, snapshot, declared scope and actual facts. A building program concerns activities and physical spaces. A request about software components has a different scope and requires a separately applicable procedure.

3. At kickoff use `R-ARCH-WBDG-AUTH` to distinguish the people advising on the brief from the owner deciding it. For site constraints use `R-ARCH-WBDG-SITE`. If an easement or other applicable restriction is unknown, report the missing fact and ask the responsible party for the controlling record. Keep the affected layout decision open.

4. Select the relevant brief, activity, adjacency and budget records by their decision goals. In the published museum birthday-room example, 28 people at 25 ft²/person gives 700 ft². Replay the original inputs and units through `R-ARCH-WBDG-EXHIBIT`. Treat its quantity as a worked example scoped to Exhibit A. Obtain the actual occupancy, activities, conditions and owner criteria for a new building.

5. At the programming-to-design transition use `R-ARCH-WBDG-HANDOFF`. Identify the owner’s authority, program revision, signed disposition and design team handoff. FAIL returns the decision to its owner. UNKNOWN calls for the missing record. A passing field check records readiness for the named handoff. Cite the actual building program revision and source locator.

6. During model exchange, the separately scoped `R-IFC-GID` checks a rooted IFC entity’s identifier record. During commissioning design review, `R-CX-REVIEW` addresses a design-comment disposition. Select those procedures only when the project reaches their stated activity. If an issue-for-review (IFR) gate is requested, obtain the project’s own gate definition and owner. The building programming procedure supplies no general IFR approval check.

For commissioning, use `R-CX-OPR-REVISION` to check acceptance of the identified Owner’s Project Requirements revision by the owner or a delegated representative. Use `R-CX-SEASONAL-DEFER` to check the condition and scheduled follow-up for a seasonal deferral. A successful scheduling check leaves the functional test open until its result is available.
