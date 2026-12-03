# Open-source engineering software survey

Entries identify documented operations and qualification questions. Published examples are evidence for their stated conditions. Trials below are proposed comparisons and have no executed results.

## 1. Mechanical CAD

1. **FreeCAD.**
   1. **Operation.** Parametric mechanical geometry and scripted modeling through Python. Use the GUI for inspection and the native document for editable history.
   2. **License.** LGPL-2.1-or-later core. Check the terms of a third-party workbench before adopting or distributing it.
   3. **Exchange trial.** Compare a parameterized part in the native document with the STEP derivative. Record dimensions, volume, occurrence placements and identifiers used for boundary scoping.
   4. **Source.** [SW-FREECAD, official documentation](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/License.md)

2. **OpenSCAD.**
   1. **Operation.** Scripted solid modeling for configurable parts. The command line can override model parameters and export supported formats.
   2. **Exchange.** STL and 3MF are mesh exchange candidates. Record which features and labels survive the derivative export.
   3. **Qualification trial.** Regenerate a coupon over two parameter values and compare the resulting dimensions and mesh validity with the source design.
   4. **Sources.** [SW-OPENSCAD, upstream source and licensing](https://github.com/openscad/openscad) · [SW-OPENSCAD-CLI, options and formats](https://files.openscad.org/documentation/manual/Using_OpenSCAD_in_a_command_line_environment.html)

## 2. Building authoring and coordination

1. **Bonsai and IfcOpenShell.**
   1. **Operation.** Author IFC buildings in Bonsai. Use IfcOpenShell's Python and C++ interfaces to process IFC, IfcConvert for exchange, and IfcTester for checking information requirements.
   2. **License.** IfcOpenShell core and Bonsai carry separate LGPL and GPL terms respectively. Use the component license listed by upstream.
   3. **Exchange trial.** Round-trip an IFC building and compare GlobalIds, hierarchy, property sets, units, placement, quantities and geometry. Check IDS requirements separately from geometry support.
   4. **Structural handoff.** Identify how the receiving engineer adds restraints, member releases, section behavior and load assignments. IFC element identity provides a way to relate the analysis idealization back to the building.
   5. **Source.** [SW-BIM, tool and component overview](https://docs.ifcopenshell.org/introduction.html)

## 3. Civil terrain and network studies

1. **QGIS and GRASS GIS.**
   1. **Operation.** Work with terrain and vector geometry in QGIS. Use GRASS r.watershed for flow accumulation and catchments. Use the Processing and command-line interfaces to repeat documented operations.
   2. **License.** QGIS uses GPL with an upstream Qt linking exception. Check the license of the specific processing component separately.
   3. **Exchange trial.** Run a synthetic elevation grid with a known catchment. Check cell size, horizontal and vertical references, NoData handling and outlet identity before sending results to drainage design.
   4. **Sources.** [SW-QGIS, license](https://qgis.org/license/) · [SW-GRASS, r.watershed operation and examples](https://grass.osgeo.org/grass-stable/manuals/r.watershed.html)

2. **EPANET and SWMM.**
   1. **EPANET operation.** Analyze pressurized water networks and water quality in the network. The model requires pipe connectivity, demands, reservoirs and operating controls.
   2. **SWMM operation.** Model rainfall-runoff and conveyance through drainage networks. The model requires catchment and conveyance inputs and their boundary conditions.
   3. **Exchange trial.** Trace node IDs, link direction, units and elevations from the survey or GIS layer into the model. Compare a simple known hydraulic case before using a calibrated network.
   4. **Sources.** [SW-EPANET, EPA capabilities and downloads](https://www.epa.gov/water-research/epanet) · [SW-SWMM, EPA capabilities and downloads](https://www.epa.gov/water-research/storm-water-management-model-swmm)

3. **Open Infra Studio.**
   1. **Operation.** The GPL-3.0-only plugin for Open CAD Studio documents LandXML import, horizontal and vertical alignment design, stationing, profiles, cross-sections, corridors, daylight and earthworks. It documents exporting alignments and road objects to IFC4X3_ADD2.
   2. **Demonstration.** The publisher's Dordrecht drawing includes a 1.2 km ring-road corridor and 178 cross-sections in the example. The publisher reports earthwork quantities from sections and the design terrain agree within 1% in that drawing.
   3. **Qualification trial.** Pin the plugin and host API versions. Verify stations and profiles before and after transfer, horizontal and vertical references, IFC alignment identity and earthwork volume against an independent check.
   4. **Source.** [SW-INFRA, example drawing and licence](https://github.com/OpenAEC-Foundation/Open-Infra-Studio)

## 4. Integrated structural CAE

1. **SALOME and salome_meca.**
   1. **Operation.** Parametric CAD through SHAPER, mesh preparation through SMESH, and post-processing in the SALOME platform. The salome_meca distribution embeds Code_Aster for analysis.
   2. **License.** SALOME platform documents an LGPL license. Embedded and optional components have their own terms.
   3. **Exchange trial.** Enter geometry and create named groups. Inspect orientation and group identity in the solver mesh; run a beam or shell check and trace the result variable back to its physical meaning and location.
   4. **Sources.** [SW-SALOME, platform operations](https://www.salome-platform.org/?page_id=23) · [SW-MECA, solver integration](https://www.salome-platform.org/?page_id=117) · [SW-ASTER-SHELL, official shell manual](https://code-aster.org/doc/v16/man_u/u2/u2.02.01.pdf)

2. **PrePoMax and CalculiX.**
   1. **Operation.** A graphical finite-element preparation and results environment around CalculiX. Define analysis sets and surfaces, assign conditions and inspect results. The solver input deck gives a separate object to review.
   2. **License.** PrePoMax is GPL-3.0. The source lists separately licensed mesh and visualization components.
   3. **Exchange trial.** Import exchange geometry, define a surface load and export the deck. Verify load units, mesh group membership and output matching before relying on a solved case.
   4. **Sources.** [SW-PREPO, workflow and component licenses](https://github.com/PrePoMax/PrePoMax) · [SW-CCX-MANUAL, solver manual 2.22](https://www.dhondt.de/ccx_2.22.pdf)

3. **Gmsh and Code_Aster as separately controlled operations.**
   1. **Operation.** Define CAD geometry or import a representation into Gmsh, generate a mesh with physical groups and transfer it to a solver. Code_Aster documentation distinguishes plate and shell formulations and buckling procedures.
   2. **Exchange trial.** Preserve and verify named regions, element order, section orientation, mesh units and solver load assignment. Compare reactions and displacement before evaluating shell stress recovery.
   3. **Sources.** [SW-GMSH-MANUAL, manual](https://gmsh.info/doc/texinfo/gmsh.pdf) · [SW-ASTER-SHELL, U2.02.01](https://code-aster.org/doc/v16/man_u/u2/u2.02.01.pdf) · [SW-ASTER-BUCKLING, U2.08.04](https://code-aster.org/doc/v16/man_u/u2/u2.08.04.pdf)

## 5. Scripted structural and multiphysics analysis

1. **OpenSees, source-available comparison tool.**
   1. **Operation.** Script structural and geotechnical models with Tcl or Python. Consider it for nonlinear or dynamic response questions.
   2. **Verification evidence.** The verification collection lists static, dynamic and eigenvalue cases compared with analytical solutions, hand calculations or other software.
   3. **Qualification trial.** Compare the elastic displacement and first frequency of a simple frame with an independent comparator before evaluating a nonlinear case. The Regents license permits internal use and modification. Its default redistribution grant is restricted to educational, research and nonprofit entities for noncommercial purposes. Commercial distribution and certain paid services require separate terms. The survey therefore treats OpenSees as a source-available comparator outside the open-source candidates.
   4. **Sources.** [SW-OPENSEES, docs](https://opensees.github.io/OpenSeesDocumentation/) · [SW-OPENSEES-VV, benchmark catalogue](https://opensees.berkeley.edu/wiki/index.php/VerificationAndValidation) · [SW-OPENSEES-LICENSE, redistribution terms](https://opensees.github.io/OpenSeesDocumentation/developer/license.html) · [SW-OPENSEES-PORTAL, verification input](https://github.com/OpenSees/OpenSees/blob/master/EXAMPLES/verification/PortalFrame2d.tcl)

2. **Kratos Multiphysics.**
   1. **Operation.** C++ framework with Python-driven cases for structural mechanics and coupled analysis. Investigate beam, shell and solid support in the relevant application.
   2. **License.** Check the project's license and the licenses of the application and optional dependencies selected for the trial.
   3. **Verification evidence.** The example repository provides structural validation problems including beam eigenvalue analysis and shell or geometric nonlinearity cases.
   4. **Qualification trial.** Pin the release and example revision. Compare the selected mode and frequency with the documented reference. Use a separate shell or stability case for the next qualification.
   5. **Sources.** [SW-KRATOS, framework](https://github.com/KratosMultiphysics/Kratos) · [SW-KRATOS-EX, examples](https://github.com/KratosMultiphysics/Examples)

3. **MOOSE.**
   1. **Operation.** Framework for coupled finite-element and finite-volume problems. Use named mesh boundaries and input blocks. Exodus provides a route to external results inspection.
   2. **License.** LGPL-2.1 framework. Verify the downstream application's license.
   3. **Qualification trial.** Start with an analytical elastic or thermal case. Record the application build, material law, boundary IDs, time discretization and output fields before attempting a coupled model.
   4. **Sources.** [SW-MOOSE, framework](https://github.com/idaholab/moose) · [SW-MOOSE-EX, example input workflow](https://mooseframework.inl.gov/getting_started/examples_and_tutorials/examples/ex01_inputfile.html)

4. **Elmer FEM.**
   1. **Operation.** ElmerGUI for model setup, ElmerGrid for mesh conversion and ElmerSolver for coupled analyses. Check support for the selected physics in its solver component.
   2. **License.** The upstream repository describes component-specific terms. Check the exact solver, GUI, converter and libraries used for the proposed distribution.
   3. **Qualification trial.** Convert a named-boundary mesh, solve steady conduction in a slab with known end temperatures, and compare the field and heat flux with independent values before using a coupled case.
   4. **Source.** [SW-ELMER, components and license policy](https://github.com/ElmerCSC/elmerfem)

## 6. Documented software use

1. **Bonsai and IfcOpenShell in a Brazilian education building.** The project team reports creating 84 HVAC asset records, sending them for manager verification and receiving the edited records back into the IFC 4.3 model. This demonstrates the reported asset-data exchange. Structural analysis transfer remains a separate qualification question. [SW-BIM-BRAZIL, Findings/Validation](https://awards.buildingsmart.org/gallery/NpJQxbDr/ZeekzpaA?search=18fe91036407d74b-1)
2. **OpenSees in the Caltrans multispan bridge research.** The report applies nonlinear analysis to three bridge models. The Salinas River bridge comparison reports initial-stiffness differences of 1.0% longitudinal and 2.6% transverse against wFrame. These values apply to the reported model comparison. [SW-OPENSEES-CALTRANS, research record](https://rosap.ntl.bts.gov/view/dot/37129) · [SW-OPENSEES-CALTRANS-ROSA-PDF, p. 75](https://rosap.ntl.bts.gov/view/dot/37129/dot_37129_DS1.pdf)
3. **SALOME distributions.** EDF's 9.16.0 release record identifies a specific baseline for the platform. The separate salome_meca index identifies the structural distribution. Use the actual installed component versions and licenses for any trial. [SW-SALOME-EDF, release](https://open-simulation-center.org/downloads/salome/SALOME/9.16.0) · [SW-MECA-EDF, package index](https://open-simulation-center.org/downloads/salome/SALOME_MECA)
4. **MOOSE example.** The ex01 input documents a diffusion model with mesh, variable, physics, boundary, execution and output blocks. It demonstrates setup and reproducible execution. Structural accuracy needs a structural benchmark. [SW-MOOSE-EX-INPUT, input file](https://github.com/idaholab/moose/blob/next/examples/ex01_inputfile/ex01.i)

5. **Bonsai in a building archaeology study.** The research authors report modeling house plot 113W4 in IFC. The work identified physical elements as IFC building components and used the model to estimate material volumes. This provides a separate example of application use through model authoring and quantity extraction. [SW-BIM-ARCHEO-XML, model and quantity methods](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12754354/fullTextXML)

## 7. Transfer and qualification requirements across the survey

1. **Identity.** Record the source revision and hash, object identifiers and native representation. Record each derivative separately.
2. **Geometry.** Verify units, dimensions, coordinate reference and local frames, section orientations and geometry changes.
3. **Analysis.** Verify material law, element formulation, mesh group, restraint, load case and result variable.
4. **Evidence.** Record whether an operation is explained by documentation, compared to a benchmark or documented in an actual project. The tool survey keeps those levels distinct.
5. **Acceptance.** Define the reference value, evaluation location, error criterion and retained transfer information before running a qualification case.
