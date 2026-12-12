# Competency questions: engineering knowledge base

These questions define the acceptance tests of the engineering knowledge base (`kb/engineering/`). Each SQL test cites a question ID. Each expected answer states the item as the source states it. Each section holds the questions of one target of the improvement loop. The section title gives the label of the target, and the `domain_id` of the target follows in backticks.

## Sources

The source IDs are the IDs of `kb/engineering/sources.jsonl`. Each row gives the title, the edition and the URI.

| ID | Title | Edition | URI |
|---|---|---|---|
| ENG-1-DAMASK-3-1-STRESS-STRAIN | DAMASK 3.1.0 How-to: Stress and strain | DAMASK 3.1.0 documentation, development pages (software worked example) | https://damask-multiphysics.org/dev/documentation/how-to_guides/stress-strain.html |
| ENG-1-FAA-IASA | International Aviation Safety Assessment Program | web edition, inspected 2026-12-03 (oversight program) | https://www.faa.gov/about/initiatives/iasa |
| ENG-1-LAMMPS-HOWTO-PERI | LAMMPS How-to: Peridynamics | current online documentation, release not pinned on the page (software method documentation) | https://docs.lammps.org/Howto_peri.html |
| ENG-2-IETF-RFC-3463 | Enhanced Mail System Status Codes | RFC 3463, January 2003 | https://www.rfc-editor.org/info/rfc3463 |
| ENG-2-IETF-RFC-5424 | The Syslog Protocol | RFC 5424, March 2009 | https://www.rfc-editor.org/info/rfc5424 |
| ENG-2-IETF-RFC-9457 | Problem Details for HTTP APIs | RFC 9457, July 2023 | https://www.rfc-editor.org/info/rfc9457 |
| ENG-2-NASA-SWEHB-SWE-050 | Software Engineering Handbook: SWE-050 Software Requirements | Version D, SWE-050 page version 115 | https://swehb.nasa.gov/ |
| ENG-2-SEMVER-2-0-0 | Semantic Versioning | 2.0.0 | https://semver.org/spec/v2.0.0.html |
| ENG-2-WBDG-ARCH-PROGRAMMING | Architectural Programming | Publisher copy retrieved 2026-12-03; publication and revision dates unknown | https://legacy.wbdg.org/design-disciplines/architectural-programming |
| ENG-3-CIDOC-CRM-7-1-3 | CIDOC Conceptual Reference Model (CIDOC CRM), RDFS encoding | version 7.1.3, February 2024, status Official (ISO Correspondence); the RDFS file encodes the specification text, which corresponds to ISO 21127 | https://cidoc-crm.org/versions-of-the-cidoc-crm |
| ENG-3-DRISCOLL-BRAUN-FNC | Fundamentals of Numerical Computation (Tobin A. Driscoll, Richard J. Braun) | online edition current on 2026-12-12; the page states no edition | https://fncbook.com/ |
| ENG-3-NPS-SOI-ARCH-ENG-DOCUMENTATION | The Secretary of the Interior's Standards and Guidelines for Architectural and Engineering Documentation | web page of the publisher; the text first appeared in the Federal Register, Vol. 68, No. 139, 2003-07-21 | https://www.nps.gov/subjects/heritagedocumentation/soi-standards-guidelines.htm |
| ENG-3-OPENSEES-TRUSS-EXAMPLE | OpenSees Examples Primer, Example 1.1: Truss Example (survey source document of the sub-domain structural-engineering) | Primer version 1.2, 2001-08-20; the web page has no version | https://opensees.berkeley.edu/OpenSees/manuals/ExamplesManual/HTML/854.htm |
| ENG-4-ENERGYPLUS-24-1-ENGREF-CONDUCTION-WALLS | EnergyPlus Engineering Reference: Conduction Through The Walls | EnergyPlus 24.1 | https://bigladdersoftware.com/epx/docs/24-1/engineering-reference/ |
| ENG-4-ENERGYPLUS-24-1-IOR-SIMULATION-PARAMETERS | EnergyPlus Input Output Reference: Group - Simulation Parameters | EnergyPlus 24.1 | https://bigladdersoftware.com/epx/docs/24-1/input-output-reference/ |
| ENG-4-FHWA-SEITS-3-3-6 | Systems Engineering for ITS: Requirements | fourth generation, December 2022 (edition from the survey; the page states no version) | https://ops.fhwa.dot.gov/seits/ |
| ENG-4-MODELICA-BUILDINGS-6-0-0-BESTEST | Modelica Buildings: Buildings.ThermalZones.Detailed.Validation.BESTEST | Buildings library v6.0.0 | https://simulationresearch.lbl.gov/modelica/ |
| ENG-5-CRHP-6727-CHURCHILL-STATION | VIA Rail - Canadian National Railway Station, Churchill, Manitoba | Register entry 6727; listed 2007-02-21; revision date unknown | https://www.historicplaces.ca/en/rep-reg/place-lieu.aspx?id=6727 |
| ENG-5-JNHT-MONA-GREAT-HOUSE | Mona Great House | Undated site entry; revision unknown | https://www.jnht.gov.jm/site_mona_great_house.php |

## Fields

1. **ID:** stable identifier `CQ-ENG-TARGET-NN`. `TARGET` is the name of the target in the key `targets` of the target list. The SQL tests cite the ID.
2. **Level:** `L1` is a lookup of stored records. `L2` needs the answer of another question, a join over several records, a transitive closure or a position in an ordered list.
3. **Question:** the question that the knowledge base must answer.
4. **Expected answer:** the answer as the source states it. It is the acceptance value of the SQL query. The expectation file `engineering_competency_expect.json` holds the same answer.
5. **Source:** the source ID, the section of the source and the line of the source file. The line counts the lines of the source file of the source list.

## Software engineering (`software`)

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-ENG-software-01 | L1 | Which class sub-codes does RFC 3463 define for the enhanced mail system status codes? | success; persistent transient failure; permanent failure. | ENG-2-IETF-RFC-3463, section 3.1, line 172; ENG-2-IETF-RFC-3463, section 3.1, line 178; ENG-2-IETF-RFC-3463, section 3.1, line 186 |
| CQ-ENG-software-02 | L1 | How many subject sub-codes does RFC 3463 define? | 8. | ENG-2-IETF-RFC-3463, section 3.2, line 202; ENG-2-IETF-RFC-3463, section 3.2, line 256 |
| CQ-ENG-software-03 | L1 | Which mail system condition does the RFC 3463 status code X.2.2 name? | mailbox full. | ENG-2-IETF-RFC-3463, section 3.3, line 368 |
| CQ-ENG-software-04 | L2 | Which subject sub-code of RFC 3463 holds the detail code mailbox full? | mailbox status. | ENG-2-IETF-RFC-3463, section 3.2, line 212; ENG-2-IETF-RFC-3463, section 3.3, line 368 |
| CQ-ENG-software-05 | L1 | Which severity levels does the Syslog Protocol (RFC 5424) define? | emergency; alert; critical; error; warning; notice; informational; debug. | ENG-2-IETF-RFC-5424, section 6.2.1, Table 2, line 564; ENG-2-IETF-RFC-5424, section 6.2.1, Table 2, line 571 |
| CQ-ENG-software-06 | L1 | Which numerical code does the Syslog Protocol (RFC 5424) give to the severity warning? | 4. | ENG-2-IETF-RFC-5424, section 6.2.1, Table 2, line 568 |
| CQ-ENG-software-07 | L1 | Which fields make up the HEADER of a syslog message in RFC 5424? | PRI; VERSION; TIMESTAMP; HOSTNAME; APP-NAME; PROCID; MSGID. | ENG-2-IETF-RFC-5424, section 6, ABNF, line 399; ENG-2-IETF-RFC-5424, section 6, ABNF, line 400 |
| CQ-ENG-software-08 | L1 | Which members does RFC 9457 define for a problem details object? | type; status; title; detail; instance. | ENG-2-IETF-RFC-9457, section 3.1.1, line 1518; ENG-2-IETF-RFC-9457, section 3.1.2, line 1537; ENG-2-IETF-RFC-9457, section 3.1.3, line 1547; ENG-2-IETF-RFC-9457, section 3.1.4, line 1557; ENG-2-IETF-RFC-9457, section 3.1.5, line 1567 |
| CQ-ENG-software-09 | L1 | Which media types does RFC 9457 use for problem details? | application/problem+json; application/problem+xml. | ENG-2-IETF-RFC-9457, section 1, line 1409 |
| CQ-ENG-software-10 | L1 | Which RFC does RFC 9457 obsolete? | RFC 7807. | ENG-2-IETF-RFC-9457, abstract, line 13 |
| CQ-ENG-software-11 | L1 | Which version number of Semantic Versioning 2.0.0 increments when you add functionality in a backward compatible manner? | minor version. | ENG-2-SEMVER-2-0-0, summary, line 10 |
| CQ-ENG-software-12 | L1 | Which role does SWE-050 of the NASA Software Engineering Handbook make responsible for the software requirements? | project manager. | ENG-2-NASA-SWEHB-SWE-050, section 1, Requirements, line 1604 |
| CQ-ENG-software-13 | L1 | Which kinds of software component does SWE-050 name for the software requirements? | COTS; GOTS; MOTS; OSS; reused software component. | ENG-2-NASA-SWEHB-SWE-050, section 1, Requirements, line 1604 |

## Systems engineering (`systems-engineering`)

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-ENG-systems-engineering-01 | L1 | Which activities make up the requirements step of the FHWA guide Systems Engineering for ITS? | elicit requirements; analyze requirements; document requirements; validate requirements; manage requirements; define acceptance criteria. | ENG-4-FHWA-SEITS-3-3-6, step table, Activities, line 611; ENG-4-FHWA-SEITS-3-3-6, step table, Activities, line 631 |
| CQ-ENG-systems-engineering-02 | L1 | How many activities make up the requirements step of the FHWA guide Systems Engineering for ITS? | 6. | ENG-4-FHWA-SEITS-3-3-6, step table, Activities, line 611; ENG-4-FHWA-SEITS-3-3-6, step table, Activities, line 631 |
| CQ-ENG-systems-engineering-03 | L1 | Which outputs does the requirements step of the FHWA guide Systems Engineering for ITS produce? | system requirements document; system verification plan; traceability matrix; system acceptance criteria. | ENG-4-FHWA-SEITS-3-3-6, step table, Outputs, line 649; ENG-4-FHWA-SEITS-3-3-6, step table, Outputs, line 661 |
| CQ-ENG-systems-engineering-04 | L1 | Which verification methods does the FHWA guide Systems Engineering for ITS name as the fundamental ways to verify a requirement? | test; demonstration; inspection; analysis. | ENG-4-FHWA-SEITS-3-3-6, Activities, Document Requirements, line 843 |
| CQ-ENG-systems-engineering-05 | L1 | How many verification methods does the FHWA guide Systems Engineering for ITS name as the fundamental ways to verify a requirement? | 4. | ENG-4-FHWA-SEITS-3-3-6, Activities, Document Requirements, line 843 |
| CQ-ENG-systems-engineering-06 | L1 | Which quality attributes of good requirements does Table 5 of the FHWA guide Systems Engineering for ITS list? | necessary; clear; complete; correct; feasible; verifiable. | ENG-4-FHWA-SEITS-3-3-6, Table 5, line 889; ENG-4-FHWA-SEITS-3-3-6, Table 5, line 914 |
| CQ-ENG-systems-engineering-07 | L1 | Which requirement classes do the requirements developers identify when they elicit requirements, according to the FHWA guide Systems Engineering for ITS? | operational requirement; maintenance requirement; performance requirement; security requirement; environmental requirement. | ENG-4-FHWA-SEITS-3-3-6, Activities, Elicit Requirements, line 738; ENG-4-FHWA-SEITS-3-3-6, Activities, Elicit Requirements, line 743 |
| CQ-ENG-systems-engineering-08 | L1 | Which red flag words does the FHWA guide Systems Engineering for ITS give for the quality attribute clear? | user friendly; optimum; real-time; and/or; etc.. | ENG-4-FHWA-SEITS-3-3-6, Table 5, Clear, line 937 |
| CQ-ENG-systems-engineering-09 | L1 | Which term does EIA Standard 632 define as something that governs what, how well, and under what conditions a product will achieve a given purpose? | requirement. | ENG-4-FHWA-SEITS-3-3-6, Overview, line 670 |
| CQ-ENG-systems-engineering-10 | L1 | Which requirements management tools does the FHWA guide Systems Engineering for ITS name for large complex ITS projects? | DOORS; Requisite-Pro. | ENG-4-FHWA-SEITS-3-3-6, Activities, Manage Requirements, line 1031 |
| CQ-ENG-systems-engineering-11 | L1 | Which artifacts have forward traceability from the system requirements in Table 6 of the FHWA guide Systems Engineering for ITS? | high-level design modules; low-level design specifications; system verification tests. | ENG-4-FHWA-SEITS-3-3-6, Table 6, line 1236; ENG-4-FHWA-SEITS-3-3-6, Table 6, line 1244 |
| CQ-ENG-systems-engineering-12 | L2 | Which step follows analysis in the basic steps of requirements definition of the FHWA guide Systems Engineering for ITS? | documentation. | ENG-4-FHWA-SEITS-3-3-6, Activities, line 704 |
| CQ-ENG-systems-engineering-13 | L2 | Which step comes directly before management in the basic steps of requirements definition of the FHWA guide Systems Engineering for ITS? | validation. | ENG-4-FHWA-SEITS-3-3-6, Activities, line 704; ENG-4-FHWA-SEITS-3-3-6, Activities, line 705 |
| CQ-ENG-systems-engineering-14 | L1 | Does the FHWA Regulation require requirements for the ITS projects that the Highway Trust Fund funds? | yes. | ENG-4-FHWA-SEITS-3-3-6, Policy or Standard for Process Step, line 1179 |

## Mechanics (`mechanics`)

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-ENG-mechanics-01 | L1 | Which strain measures does the DAMASK 3.1.0 how-to Stress and Strain Measures compute? | Euler–Almansi strain; Green–Lagrange strain. | ENG-1-DAMASK-3-1-STRESS-STRAIN, Stress and Strain Measures, line 497; ENG-1-DAMASK-3-1-STRESS-STRAIN, Stress and Strain Measures, line 498 |
| CQ-ENG-mechanics-02 | L1 | Which stress measures does the DAMASK 3.1.0 how-to Stress and Strain Measures compute? | Cauchy stress; 2nd Piola–Kirchhoff stress. | ENG-1-DAMASK-3-1-STRESS-STRAIN, Stress and Strain Measures, line 499; ENG-1-DAMASK-3-1-STRESS-STRAIN, Stress and Strain Measures, line 500 |
| CQ-ENG-mechanics-03 | L1 | Which quantity does DAMASK compute from the stress and strain measures under the assumption of monotonous elastic loading? | strain energy density. | ENG-1-DAMASK-3-1-STRESS-STRAIN, Stress and Strain Measures, line 502 |
| CQ-ENG-mechanics-04 | L1 | How many nodes does the model of the OpenSees Example 1.1 truss example hold? | 4. | ENG-3-OPENSEES-TRUSS-EXAMPLE, Example 1.1, line 26 |
| CQ-ENG-mechanics-05 | L1 | How many truss elements does the model of the OpenSees Example 1.1 truss example hold? | 3. | ENG-3-OPENSEES-TRUSS-EXAMPLE, Example 1.1, line 26 |
| CQ-ENG-mechanics-06 | L1 | Which solution algorithm does the OpenSees Example 1.1 truss example use? | Linear. | ENG-3-OPENSEES-TRUSS-EXAMPLE, Example 1.1, line 29 |
| CQ-ENG-mechanics-07 | L1 | Which integrator does the OpenSees Example 1.1 truss example use to advance the solution? | LoadControl. | ENG-3-OPENSEES-TRUSS-EXAMPLE, Example 1.1, line 29 |
| CQ-ENG-mechanics-08 | L1 | Which system of equations does the OpenSees Example 1.1 truss example use? | BandSPD. | ENG-3-OPENSEES-TRUSS-EXAMPLE, Example 1.1, line 29 |
| CQ-ENG-mechanics-09 | L1 | Which units does the OpenSees Example 1.1 truss example use? | kips; in; sec. | ENG-3-OPENSEES-TRUSS-EXAMPLE, Example 1.1, Tcl script, line 38 |
| CQ-ENG-mechanics-10 | L1 | Which peridynamics pair styles does the LAMMPS how-to Peridynamics list? | peri/eps; peri/lps; peri/pmb; peri/ves. | ENG-1-LAMMPS-HOWTO-PERI, Quick Start, line 269 |
| CQ-ENG-mechanics-11 | L1 | Which constitutive models does the LAMMPS how-to Peridynamics describe? | linear peridynamic solid model; prototype microelastic brittle model; viscoelastic solid model; elastic-plastic solid model. | ENG-1-LAMMPS-HOWTO-PERI, contents, line 186; ENG-1-LAMMPS-HOWTO-PERI, contents, line 189 |
| CQ-ENG-mechanics-12 | L1 | Which optional LAMMPS package holds the peridynamics styles? | PERI. | ENG-1-LAMMPS-HOWTO-PERI, Quick Start, line 232 |
| CQ-ENG-mechanics-13 | L2 | Which constitutive model does the pair style of the minimal example of the LAMMPS how-to Peridynamics implement? | prototype microelastic brittle model. | ENG-1-LAMMPS-HOWTO-PERI, Quick Start, minimal example, line 246; ENG-1-LAMMPS-HOWTO-PERI, contents, line 187 |

## Aeronautics and space (`aeronautics`)

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-ENG-aeronautics-01 | L1 | Which critical elements of effective aviation safety oversight does the IASA program assess? | primary aviation legislation; specific operating regulations; state civil aviation system and safety oversight functions; technical personnel qualification and training; technical guidance, tools and the provision of safety critical information; licensing, certification, authorization, and approval obligations; surveillance obligations; resolution of safety concerns. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-02 | L1 | How many critical elements of effective aviation safety oversight does the ICAO Document 9734 give? | 8. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-03 | L1 | Which ICAO document holds the critical elements of effective aviation safety oversight? | Safety Oversight Manual. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-04 | L1 | Which organization of the United Nations sets the international aviation safety standards? | International Civil Aviation Organization. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-05 | L1 | Whose ability to adhere to the international safety standards does the IASA program assess? | country. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-06 | L1 | Does the IASA program assess the ability of an individual air carrier? | no. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-07 | L1 | Which FAA division administers the IASA program? | International Programs and Policy Division. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-08 | L2 | Which FAA office supports the division that administers the IASA program? | Office of International Aviation. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-09 | L2 | Which FAA service holds the division that administers the IASA program? | Flight Standards Service. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-10 | L1 | Which FAA organization holds the Flight Standards Service? | Associate Administrator for Aviation Safety. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-11 | L1 | Which ICAO convention holds the international standards and recommended practices? | Chicago Convention. | ENG-1-FAA-IASA, IASA program page, line 1459 |
| CQ-ENG-aeronautics-12 | L1 | Which subjects of the standards and practices of the Chicago Convention does the IASA program page name? | personnel licensing; operation of aircraft; airworthiness of aircraft. | ENG-1-FAA-IASA, IASA program page, line 1459 |

## Mathematics (`mathematics`)

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-ENG-mathematics-01 | L1 | Which authors wrote the textbook Fundamentals of Numerical Computation? | Tobin A. Driscoll; Richard J. Braun. | ENG-3-DRISCOLL-BRAUN-FNC, front page, line 30 |
| CQ-ENG-mathematics-02 | L1 | Which programming languages does the online edition of Fundamentals of Numerical Computation offer? | Julia; MATLAB; Python. | ENG-3-DRISCOLL-BRAUN-FNC, front page, line 30 |
| CQ-ENG-mathematics-03 | L1 | How many numbered chapters does Fundamentals of Numerical Computation hold? | 13. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-04 | L1 | Which chapter is chapter 6 of Fundamentals of Numerical Computation? | Initial-value problems for ODEs. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-05 | L1 | Which chapter is chapter 8 of Fundamentals of Numerical Computation? | Krylov methods in linear algebra. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-06 | L2 | Which chapter follows the chapter Linear systems of equations in Fundamentals of Numerical Computation? | Overdetermined linear systems. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-07 | L2 | Which chapter comes directly before the chapter Diffusion equations in Fundamentals of Numerical Computation? | Boundary-value problems. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-08 | L2 | Which chapter number does the chapter Roots of nonlinear equations have in Fundamentals of Numerical Computation? | 4. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-09 | L2 | Which chapters lie between chapter 7 and chapter 10 of Fundamentals of Numerical Computation? | Krylov methods in linear algebra; Global function approximation. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-10 | L1 | Which back matter parts does Fundamentals of Numerical Computation hold? | appendices; glossary; index. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-11 | L1 | Which front matter parts does Fundamentals of Numerical Computation hold? | how to use this book; preface; key language differences. | ENG-3-DRISCOLL-BRAUN-FNC, table of contents, line 27 |
| CQ-ENG-mathematics-12 | L1 | Does the online edition of Fundamentals of Numerical Computation offer a Python version? | yes. | ENG-3-DRISCOLL-BRAUN-FNC, front page, line 30 |

## Physics (`physics`)

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-ENG-physics-01 | L1 | Which method does EnergyPlus 24.1 use to calculate conduction transfer functions? | state space method. | ENG-4-ENERGYPLUS-24-1-ENGREF-CONDUCTION-WALLS, Calculation of Conduction Transfer Functions, line 182 |
| CQ-ENG-physics-02 | L1 | Which method did BLAST use to calculate conduction transfer functions? | Laplace method. | ENG-4-ENERGYPLUS-24-1-ENGREF-CONDUCTION-WALLS, Calculation of Conduction Transfer Functions, line 185 |
| CQ-ENG-physics-03 | L1 | Which elements replace the higher order terms of a response factor solution with flux history terms, according to the EnergyPlus Engineering Reference? | conduction transfer function. | ENG-4-ENERGYPLUS-24-1-ENGREF-CONDUCTION-WALLS, Conduction Transfer Function Module, line 126 |
| CQ-ENG-physics-04 | L1 | Which allowable choices does EnergyPlus 24.1 give for the field Number of Timesteps per Hour? | 1; 2; 3; 4; 5; 6; 10; 12; 15; 20; 30; 60. | ENG-4-ENERGYPLUS-24-1-IOR-SIMULATION-PARAMETERS, Timestep, Field: Number of Timesteps per Hour, line 214 |
| CQ-ENG-physics-05 | L1 | Which terrain values does EnergyPlus 24.1 accept in the field Terrain of the Building object? | Country; Suburbs; City; Ocean; Urban. | ENG-4-ENERGYPLUS-24-1-IOR-SIMULATION-PARAMETERS, Building, Field: Terrain, line 437 |
| CQ-ENG-physics-06 | L1 | Which terrain description does EnergyPlus 24.1 give for the terrain value Ocean? | Ocean, Bayou flat country. | ENG-4-ENERGYPLUS-24-1-IOR-SIMULATION-PARAMETERS, Building, Field: Terrain, line 458 |
| CQ-ENG-physics-07 | L1 | Which standard defines the BESTEST validation of the Modelica Buildings library? | ANSI/ASHRAE Standard 140-2007. | ENG-4-MODELICA-BUILDINGS-6-0-0-BESTEST, package description, line 99 |
| CQ-ENG-physics-08 | L1 | Which model is the basic model of the BESTEST package of the Modelica Buildings library? | Case600FF. | ENG-4-MODELICA-BUILDINGS-6-0-0-BESTEST, package description, line 91 |
| CQ-ENG-physics-09 | L1 | Which PI controller controls heating and cooling in the BESTEST models of the Modelica Buildings library? | LimPID. | ENG-4-MODELICA-BUILDINGS-6-0-0-BESTEST, package description, line 120 |
| CQ-ENG-physics-10 | L1 | Which quantities does the BESTEST script of the Modelica Buildings library compare for free floating cases? | annual hourly integrated minimum zone air temperature; annual hourly integrated maximum zone air temperature; annual mean zone air temperature. | ENG-4-MODELICA-BUILDINGS-6-0-0-BESTEST, package description, line 105 |
| CQ-ENG-physics-11 | L1 | Which number of states in a reference material does the constant nStaRef of the BESTEST package give? | 6. | ENG-4-MODELICA-BUILDINGS-6-0-0-BESTEST, package contents, line 182 |
| CQ-ENG-physics-12 | L1 | Does EnergyPlus scale the matrix row norm when it calculates L for the exponential matrix? | no. | ENG-4-ENERGYPLUS-24-1-ENGREF-CONDUCTION-WALLS, Calculation of Conduction Transfer Functions, line 237 |

## Architecture and built heritage (`architecture-and-heritage`)

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-ENG-architecture-and-heritage-01 | L1 | Which steps make up the six-step process of architectural programming of the WBDG? | research the project type; establish goals and objectives; gather relevant information; identify strategies; determine quantitative requirements; summarize the program. | ENG-2-WBDG-ARCH-PROGRAMMING, A Six-Step Process, line 685; ENG-2-WBDG-ARCH-PROGRAMMING, A Six-Step Process, line 690 |
| CQ-ENG-architecture-and-heritage-02 | L2 | Which step follows establish goals and objectives in the six-step process of architectural programming of the WBDG? | gather relevant information. | ENG-2-WBDG-ARCH-PROGRAMMING, A Six-Step Process, line 686; ENG-2-WBDG-ARCH-PROGRAMMING, A Six-Step Process, line 687 |
| CQ-ENG-architecture-and-heritage-03 | L1 | Which categories of goals does the programmer address in the step establish goals and objectives of the WBDG six-step process? | organizational goals; form and image goals; function goals; economic goals; time goals; management goals. | ENG-2-WBDG-ARCH-PROGRAMMING, 2) Establish Goals and Objectives, line 708; ENG-2-WBDG-ARCH-PROGRAMMING, 2) Establish Goals and Objectives, line 713 |
| CQ-ENG-architecture-and-heritage-04 | L1 | How many standards does the Secretary of the Interior's Standards and Guidelines for Architectural and Engineering Documentation give? | 4. | ENG-3-NPS-SOI-ARCH-ENG-DOCUMENTATION, Standards, line 435; ENG-3-NPS-SOI-ARCH-ENG-DOCUMENTATION, Standards, line 441 |
| CQ-ENG-architecture-and-heritage-05 | L1 | Which standard for architectural and engineering documentation requires materials that are readily reproducible, durable, and in standard sizes? | Standard III. | ENG-3-NPS-SOI-ARCH-ENG-DOCUMENTATION, Standards, line 439 |
| CQ-ENG-architecture-and-heritage-06 | L1 | Which direct superclasses does CIDOC CRM 7.1.3 give to the class Human-Made Object? | Physical Object; Physical Human-Made Thing. | ENG-3-CIDOC-CRM-7-1-3, class E22, line 782 |
| CQ-ENG-architecture-and-heritage-07 | L2 | Which classes are ancestors of the class Human-Made Object in CIDOC CRM 7.1.3? | Physical Object; Physical Human-Made Thing; Physical Thing; Human-Made Thing; Legal Object; Thing; Persistent Item; CRM Entity. | ENG-3-CIDOC-CRM-7-1-3, class E22, line 782; ENG-3-CIDOC-CRM-7-1-3, class E18, line 683 |
| CQ-ENG-architecture-and-heritage-08 | L1 | Which class does CIDOC CRM 7.1.3 give as the domain of the property has produced? | Production. | ENG-3-CIDOC-CRM-7-1-3, property P108, line 7129 |
| CQ-ENG-architecture-and-heritage-09 | L1 | Which class does CIDOC CRM 7.1.3 give as the range of the property has produced? | Physical Human-Made Thing. | ENG-3-CIDOC-CRM-7-1-3, property P108, line 5216 |
| CQ-ENG-architecture-and-heritage-10 | L1 | Which superproperties does CIDOC CRM 7.1.3 give to the property has produced? | has modified; brought into existence. | ENG-3-CIDOC-CRM-7-1-3, property P108, line 7131; ENG-3-CIDOC-CRM-7-1-3, property P108, line 6322 |
| CQ-ENG-architecture-and-heritage-11 | L1 | Which establishment year does the Jamaica National Heritage Trust give for the Mona Estate? | 1681. | ENG-5-JNHT-MONA-GREAT-HOUSE, Mona Great House, line 624 |
| CQ-ENG-architecture-and-heritage-12 | L1 | Which architectural style does Mona Great House have? | Jamaican Georgian architecture. | ENG-5-JNHT-MONA-GREAT-HOUSE, Mona Great House, line 623 |
| CQ-ENG-architecture-and-heritage-13 | L1 | How many rooms does Mona Great House have? | 13. | ENG-5-JNHT-MONA-GREAT-HOUSE, Mona Great House, line 623 |
| CQ-ENG-architecture-and-heritage-14 | L1 | Which railway does the VIA Rail - Canadian National Railway Station at Churchill serve as the terminus of? | Hudson Bay Railway. | ENG-5-CRHP-6727-CHURCHILL-STATION, Description of historic place, line 36 |
| CQ-ENG-architecture-and-heritage-15 | L1 | Which act gives the heritage designation of the VIA Rail - Canadian National Railway Station at Churchill? | Heritage Railway Stations Protection Act. | ENG-5-CRHP-6727-CHURCHILL-STATION, Recognition, line 293 |
