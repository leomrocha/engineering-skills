# Proposed profile revisions and structural simulation skill

These are research proposals for the existing engineering profiles. Their acceptance checks describe future exercises.

## 1. Mechanical engineer

1. **Add a concept and test workflow.** Trace operating duty to a measurable requirement, compare mechanisms, declare the chosen test article and decide whether the evidence warrants a redesign. Use the URI project for a concept-to-prototype case and MMPACT for test design and instrumentation effects. [MA-01](https://digitalcommons.uri.edu/mechanical-engineering-capstones/164/) · [MA-02-TEST](https://ntrs.nasa.gov/citations/20240010184)
2. **Provide a collaboration exercise.** Give the mechanical engineer and test specialist successive fixture or instrumentation proposals. Check that they agree the expected measurement and control any change in load or motion caused by the instrumentation.
3. **Expected work product.** A design decision record, test article identity, acceptance criterion and revision recommendation. It passes if the test result is applied only to the configuration and conditions supported by the evidence.

## 2. Architect

1. **Add a brief-to-detail and use-feedback workflow.** Trace a user activity to a plan or section decision, resolve a detailed interface with structural and construction participants, and check the building against evidence from occupation. Use Maison pour Tous for participatory design-build and PREBAT for observed building operation. [MA-03](https://explearn.archi/etudes-de-cas/maison-pour-tous) · [MA-04](https://doc.cerema.fr/digitalCollection/DigitalCollectionAttachmentDownloadHandler.ashx?documentId=598557&parentDocumentId=598556&skipCopyright=true&skipWatermark=true#page=4)
2. **Provide a collaboration exercise.** Give the architect and structural engineer a proposed opening change. Have the builder identify its sequence implications. Check that the revised detail preserves the intended use and resolves the material and structural interface.
3. **Expected work product.** A brief-to-drawing trace, interface decision and in-use check. It passes if another reviewer can find the requirement, drawing revision and observation.

## 3. Civil engineer

1. **Add a field-to-design and as-built workflow.** Reconcile multiple site observations and stakeholder evidence, document changes to infrastructure options, and check the installed configuration before handoff. Use Livron for an approved geometry change and Carmont for the consequences of an incomplete site-change exchange. [CS-01](https://www.cerema.fr/fr/actualites/cerema-intervient-preserver-pont-lors-construction-ouvrage) · [CS-03](https://assets.publishing.service.gov.uk/media/62274faa8fa8f526def96f5c/R022022_220310_Carmont_Synopsis.pdf)
2. **Provide a collaboration exercise.** Give the civil designer and foundation reviewer the same excavation proposal. Require a traceable revision, a site observation and an indication of what the operator must receive at handoff.
3. **Expected work product.** A field evidence record, revised geometry decision, construction check and as-built handoff. It passes if the receiving reviewer can tell which route, elevation or constraint was changed and why.

## 4. Structural engineer

1. **Add existing-structure assessment and staged load-path workflows.** Relate inspection damage to mechanism and current loads. Compare intervention options. Trace the load at each stage of construction or alteration. Use Autreville for rehabilitation and Graves Avenue for temporary supports and placement. [CS-02](https://www.cerema.fr/fr/actualites/viaduc-autreville-conforte-solution-innovante-mise-oeuvre) · [CS-05](https://www.fhwa.dot.gov/bridge/pubs/07022/chap07.cfm)
2. **Provide a collaboration exercise.** Ask the structural engineer and contractor to iterate a support-release sequence. Ask the independent reviewer to check the revised restraints against the actual condition of the work.
3. **Expected work product.** A stage-specific load-path note and checked construction handoff. It passes if every stage identifies what transfers load, what can release, and the evidence required before release.

## 5. Structural simulation skill

1. **Trigger.** Use for a defined structural prediction when numerical modeling can answer the engineering question within its stated assumptions.
2. **Inputs.** Require the quantity and evaluation location, decision criterion, geometry and material revisions, units, coordinate frames, load combinations, restraints and construction or operating states. Identify input owners. Obtain the expected accuracy from the decision.
3. **Dependencies.** Use a qualified mesher, solver and results reader for the modeling class. Record versions and exchange formats. Select candidates from the software survey after the engineering question is fixed.
4. **Idealize.** State how beams, shells, solids, connectors, restraints and contact represent the actual structure. Record the scope of any omitted behavior. Trace section orientation, offsets and boundary IDs across transfer.
5. **Verify numerics.** Check units, reactions, deformation directions, connectivity and the requested output against an independent result. Study mesh, increment or solver sensitivity where material to the decision. Record numerical tolerances for the chosen quantity.
6. **Compare physical behavior.** Use test or service measurements under matching conditions where available. Record experimental and numerical comparisons separately, including reference revision and disagreement.
7. **Return results.** Provide the model and input revisions, solver settings, results with conditions, checks and permitted interpretation. Report reactions with location, direction and simultaneous load case.
8. **Failure behavior.** If the requested output is unsupported by the inputs or idealization, identify the affected result and the missing check. Preserve failed attempts and evidence for the next revision.
9. **Qualification.** Start with a closed-form beam benchmark with forces and displacements. Exercise modal response, shell stress or force recovery, buckling and nonlinear contact in separate representative cases before treating each operation as qualified. Set the metric and tolerance before running each trial. The proposed sequence is not an executed qualification.
