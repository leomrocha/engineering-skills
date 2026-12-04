# Review source-pinned simulator evidence intake: LAMMPS How-to: Peridynamics

Resource `R-SIM-LAMMPS-PERI-HOWTO`, revision 1.

The how-to describes peridynamic bonds and model options, and identifies required particle/bond style and damage reporting fields. A linked SI example specifies a lattice spacing 0.0005 m, timestep 1e−7 s, and run of 2000 steps.

Scope: Method/input-field discovery only; use numeric example only with a matching release and full case files.

Stage: simulation source review / evidence intake

Prerequisites: Pin source, edition, exact locator, units/conditions, access rights, and distinguish publisher statements from local execution.

Exceptions: No LAMMPS run. The docs page is mutable; record’s branch/version metadata is not a stable release pin. Performance measurements do not establish physical validity. Exact manual/example redistribution rights not verified.

Stop: Do not report a solver run, physical validation, legal compliance, or design acceptance based on this source-intake check.

Output: A source-backed documentation disposition; never a solver result or design acceptance.

Acceptance: All required source identity, locator, scope and execution-status fields match this intake record.

1. **check-edition_pin** Confirm edition pin.

   Applies when: Method/input-field discovery only; use numeric example only with a matching release and full case files.

   Input: edition_pin

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: edition_pin

2. **check-case_or_document_locator** Confirm case or document locator.

   Applies when: Method/input-field discovery only; use numeric example only with a matching release and full case files.

   Input: case_or_document_locator

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: case_or_document_locator

3. **check-run_status** Confirm run status.

   Applies when: Method/input-field discovery only; use numeric example only with a matching release and full case files.

   Input: run_status

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: run_status

4. **check-source_bytes_distributed** Confirm source bytes distributed.

   Applies when: Method/input-field discovery only; use numeric example only with a matching release and full case files.

   Input: source_bytes_distributed

   Complete when: Matches the pinned paraphrase and limitation.

   Linked step or source: source_bytes_distributed

5. **check-example_timestep** Compare the source-reported value, condition and unit status.

   Applies when: Method/input-field discovery only; use numeric example only with a matching release and full case files.

   Input: example_timestep

   Complete when: Matches the cited source statement without assigning an absent unit.

   Linked step or source: example_timestep

actual_solver_run: not run

rights_status: metadata and original paraphrase only; redistribution of source text/code not asserted

software_license: Official LAMMPS project pages identify GPLv2 for software; documentation/example content reuse not inferred.

source_kind: software method documentation

source_representation_sha256: not downloaded; source bytes not retained

source_representation_url: https://docs.lammps.org/Howto_peri.html

Source: LAMMPS developers / Sandia National Laboratories, LAMMPS How-to: Peridynamics, Current documentation states BPM peridynamics added in LAMMPS 2Sep2026; page itself not release-pinned, Peridynamic model and BPM-based peridynamics sections; linked examples/bpm/peri/benchmark. https://docs.lammps.org/Howto_peri.html
