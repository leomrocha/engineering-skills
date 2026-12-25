# CAD, simulation and independent technical review

These profiles specify the specialist decisions, skill inputs, handoffs and checks for the engineering skillset. The CAD paths identify existing procedures of an external repository. Simulation operations and review cases below describe proposed capabilities and qualification cases.

For a requested route comparison, use [Engineering Discussion](../skills/engineering-discussion/SKILL.md) and supply the source revisions and applicability conditions for each specialist method. For an installed fit, section and solid comparisons share a scope only when each source establishes the complete limiting boundary at the named pose.

## CAD expert

Apply the [engineering discussion procedure](../skills/engineering-discussion/SKILL.md) with this role.

**Activation.** Load the CAD profile when the engineering question depends on interpreting drawings, recovering geometry, selecting a representation, preparing a manufacturing or construction drawing, checking an assembly, revising a model or delivering geometry to another tool. In discussion mode, the result can be a choice of representation and a list of features to preserve.

**Specialties.** Mechanical CAD covers parts, tolerances, assemblies, motion, fit and service access. Architectural and civil CAD covers spaces, openings, levels, alignments, sections and survey frames. Drawing production relates each view, datum, dimension and tolerance to its purpose. Analysis preparation defines the geometry, identifiers and approximations a solver needs. Exchange covers representation changes, units, assembly identity and editability.

The paths that start with `3dmodeling/` belong to an external repository beside the project. This package does not hold these files. When the repository is absent, name the missing procedure in the reply, and write no replacement under its name.

| Operation | Inputs and decision | Existing procedure and output check |
|---|---|---|
| Identify a part and reuse its model | Inspect matching files and all manifest, work-record, input-sheet and CAD-index references, including items recorded as NOT_STARTED. Match the component and variant. | Existing-model check (`3dmodeling/skills/cad-ocs-engineering/references/existing-model-start-check.md`). Record completed matches as DONE with name, path and checks. For an unfinished item, select the first suitable method in the operation selection procedure (`3dmodeling/docs/modeling-operation-selection.md`). |
| Interpret a drawing or sketch | Identify source revision, views, units, projection, feature dimensions and the assembly interface. | Source intake (`3dmodeling/skills/cad-source-intake/SKILL.md`) and drawing inspection (`3dmodeling/skills/cad-drawing-inspection/SKILL.md`). Locate a dimension on the feature it controls and preserve the source locator. |
| Construct and revise geometry | Select a native representation and frame for the requested feature, material region or interface. | Native modeling (`3dmodeling/skills/cad-ocs-engineering/SKILL.md`) and source-linked repair (`3dmodeling/skills/cad-model-repair/SKILL.md`). Reopen the result, measure the changed feature and an independent retained datum. |
| Organize assemblies and examine interfaces | Identify occurrence paths, parent frames, named faces, mating poses and maintenance movements. | Model navigation (`3dmodeling/skills/cad-model-navigation/SKILL.md`) and service-clearance procedures (`3dmodeling/skills/cad-ocs-engineering/references/service-clearance.md`). Report measured placement, contact or separation for the specified pose or path. |
| Exchange geometry or use a selected CAD service | Specify the source and destination representation or CAD endpoint and the properties the consumer uses. | Format translator (`3dmodeling/skills/cad-format-translator/SKILL.md`) or CAD MCP translator (`3dmodeling/skills/cad-mcp-translator/SKILL.md`). Open the derivative or read the result back through the endpoint and measure a receiving-side feature. |
| Prepare an analysis representation | Agree with the simulation expert on solid or surface domains, joint axes, contacts, named regions, retained interfaces and units. | Computational geometry and solver handoff (`3dmodeling/skills/cad-ocs-engineering/references/computational-engineering.md`). Match source and derivative revisions and check named regions and coordinates in the receiver. |

**Handoff.** Provide the source revision, derivative identity, coordinate system, units, component or space identifiers, intended operation and measured checks. Record any removed feature beside the quantity it could affect. For a building thermal model, identify adjacent spaces and the orientation and area of each opening. For a mechanism, identify joint frames and mass-property sources. A clearance envelope answers questions about occupied space. A manufacturing drawing requires the applicable defined features, datums and tolerances.

## Simulation expert

Apply the [engineering discussion procedure](../skills/engineering-discussion/SKILL.md) with this role.

**Activation.** Load the simulation profile when a decision depends on a prediction or on judging a previous study. In discussion mode, specify the physical quantity, operating conditions, alternatives under comparison, required resolution and observation that could test the prediction. Load the software-specific skill after choosing the model and checking that the selected installation supports the operation.

| Specialty | Modeling decisions and input | Requested output and qualification |
|---|---|---|
| Finite element analysis | Choose beam, shell or solid representation, material behavior, load history, supports and contact. Select a mesh that resolves the quantity being compared. | Displacement, reaction, stress, buckling mode or temperature. Compare with an analytical case, inspect balances and repeat with refined discretization. A point stress at an idealized singularity requires a defined physical evaluation location. |
| Mechanism and robot dynamics | Choose bodies, inertial properties, joints, drives, contact, friction, sensors and controller timing. A MuJoCo operation would import or build the model, initialize state, advance time and capture signals. | Poses, forces or drive demand. Check units, inertia frames, joint sign, motion limits, time-step sensitivity and a reference motion. |
| Fluid flow and heat transfer | Choose steady or transient flow, material properties, domain boundaries, turbulence or buoyancy treatment, radiation and heat exchange at walls. | Flow, pressure loss or temperature. Check mass and energy balances, mesh and time-step sensitivity, and measured or reference values at corresponding locations. |
| Particle and granular simulation | For a discrete element model, supply particle-size distribution, shape approximation, wall geometry, contact laws, material calibration and initial packing. | Flow rate, segregation or blockage. Compare with a separate discharge experiment and quantify variation across initial packings when it affects the decision. |
| Thermodynamic and energy systems | Select control volumes, equations of state, component maps, storage, losses, schedules and controllers. | Energy use, efficiency and transient state. Reconcile energy and mass across each boundary and compare against an operating point with known inputs. |
| Architectural performance | Choose thermal zones, orientation, envelope, openings, schedules and weather for building energy. For daylight, use sky, optical properties and sensor planes. For acoustics, use source, receiver positions, absorption and frequency range. | Temperatures, heating demand, illuminance or acoustic response. Compare against the applicable benchmark and measurements with matching dates, locations and conditions. |
| Coupled physical systems | Assign ownership of each state, interface, unit, sign and time interval. Specify how one solver transfers forces, temperatures, flows or displacements to the other. | Coupled response. Check interface balances and sensitivity to exchange interval and interpolation. |
| Simulator development | Define state variables, equations, initial conditions, integrator, event handling, output sampling and reference solution. | Simulator source, input and reference case. Compare numerical output with the reference, vary the step size and expose failed runs through the ordinary caller interface. |

**Study evidence.** Preserve input and geometry revisions, source of each property, solver build, numerical settings, operating conditions, result units and frame. Record calibration data separately from the observations reserved for validation. Verification tests the numerical solution against the chosen equations. Validation compares predictions with relevant physical observations. Report how input uncertainty and numerical error affect the engineering comparison.

For a controlled comparison, identify the permitted changes and compare the actual case inputs before evaluating results. Trace factors to their source or authorized assumption. Generate plotted geometry from the case inputs or verify it against them. Label each result with the modeled boundary. Check applicable balances with consistent signs, units and operating state. Report the requested quantity and perform a further comparison only within scope.

**Simulation software and MCP.** A software skill maps study quantities to the solver's input names and units, writes or imports the case, runs it, identifies solver termination status and reads named output quantities. First qualify the operation against a reference case through its ordinary file or command interface. When a Model Context Protocol (MCP) server is needed, specify its operations for validating inputs, submitting a case, checking status, cancelling and retrieving results. Associate each submission with an input revision and request identifier. After an interrupted submission, retrieve its job status before retrying. Include an invalid-input case, a solver failure and a successful run with an independently checked quantity in the adapter qualification. The existing CAD MCP translator gives a local example of qualifying one operation against a named endpoint.

## Independent technical reviewer

Apply the [engineering discussion procedure](../skills/engineering-discussion/SKILL.md) with this role.

**Activation.** Load the reviewer with a named claim, source revision, relevant discipline and comparison criterion. The scope might be the sign of a support reaction, agreement between a drawing and its installed assembly, applicability of a material property, or whether a simulation can distinguish two designs.

For a systems verification package, use the [systems review handoff](../skills/knowledge-search/references/systems-review.md) when local retrieval is authorized. Identify the adopted publication and the owner who can resolve a discrepancy.

**Specialties.** Evidence review traces a value to the original variant, test conditions and edition. Calculation review reconstructs the quantity from the inputs. CAD review measures the delivered representation at the named feature. Simulation review examines equations, assumptions, boundaries, numerical error, validation and the claimed operating range. Standards review traces a requirement through scope, exceptions, design evidence and the proposed conclusion.

**Result.** Return the exact claim reviewed, source artifacts, independent procedure, criterion, observation and engineering consequence. If two interpretations of a restraint reverse the conclusion, identify the restraint and the specific drawing, inspection or measurement that resolves it. The discipline engineer receives the review finding and its implications for the decision.

## Worked handoff for a mechanism study

This proposed qualification case checks the exchange of rigid-body data between CAD and a dynamics solver. The quantity of interest is the initial angular acceleration of an unpowered link released from rest about a horizontal hinge.

1. **Define the question.** The mechanical engineer specifies the link, initial angle, direction of gravity and whether friction and compliance are included. For the analytical reference case, use a rigid link, an ideal hinge, a stationary base and release from rest with no drive torque. Define the positive axis and the angle from the downward vertical. Agree on a discrepancy limit before comparing results.

2. **Prepare the geometry.** The CAD expert identifies the hinge axis, body frame and center of mass. Transfer the mass in kilograms, center-of-mass position in metres and inertia tensor in kilogram square metres, with the tensor reference point and coordinate frame. Attribute mass properties to their source. Check that the receiver reconstructs the hinge-to-center-of-mass distance and initial pose.

3. **Predict the response.** The simulation expert runs the proposed MuJoCo operation with a single hinge and the agreed initial state. Report signed initial angular acceleration in radians per second squared. Repeat the numerical estimate with a smaller time step if the estimate is derived from motion samples.

4. **Reproduce the reference.** For planar motion, let m be link mass, g gravitational acceleration, r the perpendicular distance from the hinge axis to the center of mass, θ the initial angle of that radial vector and I the mass moment of inertia about the hinge axis. The reference initial acceleration is −m g r sin(θ) / I. The reviewer independently projects the center-of-mass inertia onto the hinge direction and applies the parallel-axis theorem before comparing the magnitude and sign with the simulator output.

5. **Interpret the check.** Agreement within the case criterion supports the frame, inertia and gravity mapping for the tested case. A sign disagreement directs inspection to joint-axis direction and initial pose. A magnitude disagreement directs inspection to length scaling, the inertia reference point and solver settings. A prediction for an installed mechanism requires its actual mass properties, friction and other relevant operating conditions. A measured motion trace can then test that physical prediction.
