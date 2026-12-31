# Bibliography and design references

[Engineering Skills](README.md) › [Sources, validation and direction](DOCUMENTATION.md#sources-validation-and-direction)

Engineering Skills uses different sources for different tasks. A design reference explains an architectural choice. An engineering source supplies the edition and passage behind a rule. A software comparison records an alternative that the project studied. The [source and reuse register](SOURCE-REGISTER.md) gives attribution and reuse terms.

**On this page** — [Cognitive architecture and memory](#cognitive-architecture-and-memory) · [Project inspirations and related work](#project-inspirations-and-related-work) · [Semantic architectures and inference engines](#semantic-architectures-and-inference-engines) · [Controlled language and multilingual models](#controlled-language-and-multilingual-models) · [Engineering publications, standards and handbooks](#engineering-publications-standards-and-handbooks) · [Ontology methods, standards and software](#ontology-methods-standards-and-software) · [Language publications and specifications](#language-publications-and-specifications) · [Engineering source collection](#engineering-source-collection) · [Retrieval and model research](#retrieval-and-model-research) · [Client and installation references](#client-and-installation-references)

## Cognitive architecture and memory

| Reference | Relation to Engineering Skills |
|---|---|
| Alan Baddeley, “Working Memory,” *Science*, 1992. [Paper](https://doi.org/10.1126/science.1736359) | Cognitive background for the distinction between current task context and records available for later recall. |
| William B. Scoville and Brenda Milner, “Loss of Recent Memory After Bilateral Hippocampal Lesions,” 1957. [Paper](https://doi.org/10.1136/jnnp.20.1.11) | Clinical evidence about human memory. The software uses explicit record identifiers and revisions. |
| John E. Laird, *The Soar Cognitive Architecture*, MIT Press, 2012. [Book catalogue, ISBN 9780262122962](https://search.worldcat.org/isbn/9780262122962) | Further reading on cognitive architectures. The project's own [recall tests](tests/test_functional_recall.py) document its software behavior. |

## Project inspirations and related work

| Project | Relevance |
|---|---|
| [BMAD Method](https://docs.bmad-method.org/) | The [profile catalogue](profiles/README.md) credits BMAD as a design reference for discipline-specific roles. |
| [SpannerCG](https://github.com/cloudspannerecosystem/spannercg) | Reference project for indexing source code as a graph and following calls and change impacts. |
| [DBpedia: Systems engineering](https://dbpedia.org/data/Systems_engineering.ttl) | The knowledge collection uses the public entity identifier and English label for discovery. |
| [Wikipedia contributors: Systems engineering, revision 1389050366](https://en.wikipedia.org/w/index.php?title=Systems_engineering&oldid=1389050366) | The collection identifies the article revision used for topic discovery. Engineering claims retain separate engineering sources. |
| [SQLite FTS5](https://www.sqlite.org/fts5.html) | The search research documents tokenization, full-text indexing and BM25 ranking. |
| [CAD Models](https://leomrocha.github.io/cad-models/) and [3D CAD Modeling](https://leomrocha.github.io/3d-cad-modeling/) | Related public catalogues and procedures for engineering tasks that require a part, assembly or drawing. |

## Semantic architectures and inference engines

RDF represents statements as triples. RDFS, OWL and SKOS supply vocabulary for classes, relations and concepts. In Engineering Skills, the [local reasoning engine](kb/reasoning.py) applies SQL rules and records the premises behind derived facts. An [optional OWL 2 RL check](kb/requirements-reasoning.txt) uses RDFLib and OWL-RL. Apache Jena and Owlready2 appear in the ontology source collection as software references.

## Controlled language and multilingual models

ASD STEMG, *ASD-STE100 Simplified Technical English*, Issue 9, 15 January 2025, supplies the edition reference. The [official FAQ](https://www.asd-ste100.org/STE_faq.html) illustrates writing rules. The [controlled-language guide](docs/controlled-language.md) connects selected rules to grammar models, examples and checks.

Richard Ryan, *Les langues contrôlées : une valeur ajoutée pour le traducteur* (2009), describes the French instruction forms used in the project examples. The German examples draw on German software message catalogues. The language source list below includes French, German, Italian and Portuguese writing guidance. [Ryan paper](https://shs.hal.science/halshs-00598892v1)

The search study covers *Multilingual E5 Text Embeddings: A Technical Report* and the multilingual-e5-small model card as retrieval research. The French and German sentence grammars in this repository encode specific sentence forms. [E5 report](https://www.microsoft.com/en-us/research/publication/multilingual-e5-text-embeddings-a-technical-report/) · [Model card](https://huggingface.co/intfloat/multilingual-e5-small)

## Engineering publications, standards and handbooks

The [complete engineering edition register](kb/engineering/registers/complete-source-register-0523.md) lists publishers, titles, editions, links and indexed coverage. It includes the NASA *Systems Engineering Handbook*, ESA software engineering guides, ECSS standards, architectural practice handbooks and software manuals. The [engineering practice references](research/engineering-practice/sources.md) give the sources behind the individual cases.

### Books and standards cited by the ESA guides

The following citations come from the guides' bibliographies. The [citation records](kb/engineering/depth/esa-22/bibliography.jsonl) identify the guide, page and item for each entry.

- ESA Software Engineering Standards, ESA PSS-05-0 Issue 2, February 1991.
- IEEE Standard Glossary for Software Engineering Terminology, ANSI/IEEE Std 610.12-1990.
- IEEE Guide to Software Requirements Specifications, ANSI/IEEE Std 830-1984.
- SSADM Version 4, NCC Blackwell Publications, 1991
- Software Evolution Through Rapid Prototyping, Luqi, in COMPUTER, May 1989
- Structured Rapid Prototyping, J.Connell and L.Shafer, Yourdon Press, 1989.
- Structured Analysis and System Specification, T.DeMarco, Yourdon Press, 1978.
- IEEE Standard for Software Reviews and Audits, IEEE Std 1028-1988.
- Structured Systems Analysis and Design Methodology, G.Cutts, Paradigm, 1987.
- The Z Notation - a reference manual, J.M.Spivey, Prentice-Hall, 1989.
- Systematic Software Development Using VDM, C.B.Jones, Prentice- Hall, 1986.
- Structured Development for Real-Time Systems, P.T.Ward & S.J.Mellor, Yourdon Press, 1985. (Three Volumes).
- System Development, M.Jackson, Prentice-Hall, 1983.
- Communicating Sequential Processes, C.A.R.Hoare, Prentice Hall International, 1985.
- Programming with parameterised abstract objects in OBJ, Goguen J A, Meseguer J and Plaisted D, in Theory and Practice of Software Technology, North Holland, 1982.
- A Calculus for Communicating Systems, R.Milner, in Lecture Notes in Computer Science, No 192, Springer-Verlag.
- Structured Analysis for Requirements Definition, D.T.Ross and K.E.Schoman, IEEE Transactions on Software Engineering, Vol SE-3, No 1, January 1977.
- Object-Oriented Analysis, P.Coad and E.Yourdon, Second Edition, Yourdon Press, 1991.
- Petri Nets, J.L.Petersen, in ACM Computing Surveys, 9(3) Sept 1977.
- Structured Analysis (SA): A Language for Communicating Ideas, D.T.Ross, IEEE Transactions on Software Engineering, Vol SE-3, No 1, January 1977.
- Principles of Software Engineering Management, T.Gilb, Addison- Wesley.
- The STARTs Guide - a guide to methods and software tools for the construction of large real-time systems, NCC Publications, 1987.
- Software function, source lines of code, and development effort prediction: a software science validation, A.J.Albrecht and J.E.Gaffney, IEEE Transactions on Software Engineering, vol SE-9, No 6, November 1983.
- Software Reliability Assurance for ESA space systems, ESA PSS-01- 230 Issue 1 Draft 8, October 1991.
- Object-Oriented Modeling and Design, J.Rumbaugh, M.Blaha, W.Premerlani, F.Eddy and W.Lorensen, Prentice-Hall, 1991
- Object-Oriented Systems Analysis - Modeling the World in Data, S.Shlaer and S.J.Mellor, Yourdon Press, 1988
- Object Lifecycles - Modeling the World in States, S.Shlaer and S.J.Mellor, Yourdon Press, 1992.
- Object-Oriented Design with Applications, G.Booch, Benjamin Cummings, 1991.
- ESA Software Engineering Standards, ESA PSS-05-0 Issue 2 February 1991.
- Object Oriented Development, G.Booch, in IEEE Transactions on Software Engineering, VOL SE-12, February 1986.
- Hood Reference Manual, Issue 3, Draft C, Reference WME/89-173/JB HOOD Working Group, ESTEC, 1989.
- The Practical Guide to Structured Systems Design, M.Page-Jones, Yourdon Press, 1980.
- IEEE Recommended Practice for Software Design Descriptions, ANSI/IEEE Std 1016-1987.
- IEEE Standard Dictionary of Measures to Produce Reliable Software, IEEE Std 982.1-1988.
- IEEE Guide for the Use of IEEE Standard Dictionary of Measures to Produce Reliable Software, IEEE Std 982.2-1988.
- Structured Design: Fundamentals of a Discipline of Computer Program and Systems Design, E. Yourdon and L. Constantine, Yourdon Press, 1978.
- Structured Analysis and System Specification, T. DeMarco, Yourdon Press, 1978.
- Principles of Program Design, M. Jackson, Academic Press, 1975.
- Software Engineering with Ada, second edition, G.Booch, Benjamin/Cummings Publishing Company Inc, 1986.
- A complexity Measure, T.J.McCabe, IEEE Transactions on Software Engineering, Vol. SE-2, No. 4, December 1976.
- Object-Oriented Design, P. Coad and E. Yourdon, Prentice-Hall, 1991.
- The Object-Oriented Structured Design Notation for Software Design Representation, A.I. Wasserman, P.A. Pircher and R.J. Muller, Computer, March 1990.
- Object-Oriented Design with Applications, G. Booch, Benjamin- Cummings, 1991.

## Ontology methods, standards and software

The [collection register](kb/ontology-engineering/sources.jsonl) identifies the edition and publisher.

- W3C. [RDF 1.1 Concepts and Abstract Syntax](https://www.w3.org/TR/rdf11-concepts/).
- W3C. [RDF 1.2 Concepts and Abstract Syntax](https://www.w3.org/TR/rdf12-concepts/).
- W3C. [RDF 1.1 Semantics](https://www.w3.org/TR/rdf11-mt/).
- W3C. [RDF 1.1 Turtle](https://www.w3.org/TR/turtle/).
- W3C. [RDF Schema 1.1](https://www.w3.org/TR/rdf-schema/).
- W3C. [OWL 2 Document Overview](https://www.w3.org/TR/owl2-overview/).
- W3C. [OWL 2 Primer](https://www.w3.org/TR/owl2-primer/).
- W3C. [OWL 2 Structural Specification and Functional-Style Syntax](https://www.w3.org/TR/owl2-syntax/).
- W3C. [OWL 2 Profiles](https://www.w3.org/TR/owl2-profiles/).
- W3C. [OWL 2 Direct Semantics](https://www.w3.org/TR/owl2-direct-semantics/).
- W3C. [OWL 2 RDF-Based Semantics](https://www.w3.org/TR/owl2-rdf-based-semantics/).
- W3C. [OWL 2 Mapping to RDF Graphs](https://www.w3.org/TR/owl2-mapping-to-rdf/).
- W3C. [SKOS Reference (appendix: SKOS-XL)](https://www.w3.org/TR/skos-reference/).
- W3C. [SKOS Primer](https://www.w3.org/TR/skos-primer/).
- W3C OntoLex Community Group. [Lexicon Model for Ontologies (OntoLex-Lemon)](https://www.w3.org/2016/05/ontolex/).
- W3C. [Shapes Constraint Language (SHACL)](https://www.w3.org/TR/shacl/).
- W3C. [SHACL Advanced Features](https://www.w3.org/TR/shacl-af/).
- W3C. [SPARQL 1.1 Query Language](https://www.w3.org/TR/sparql11-query/).
- W3C. [SPARQL 1.1 Entailment Regimes](https://www.w3.org/TR/sparql11-entailment/).
- W3C. [SWRL: A Semantic Web Rule Language](https://www.w3.org/submission/SWRL/).
- W3C. [PROV-O: The PROV Ontology](https://www.w3.org/TR/prov-o/).
- W3C. [Data Catalog Vocabulary (DCAT) Version 3](https://www.w3.org/TR/vocab-dcat-3/).
- DCMI. [DCMI Metadata Terms](https://www.dublincore.org/specifications/dublin-core/dcmi-terms/).
- Stanford. [Ontology Development 101 (Noy, McGuinness)](https://protege.stanford.edu/publications/ontology_development/ontology101.pdf).
- AAAI. [METHONTOLOGY: From Ontological Art Towards Ontological Engineering (Fernández-López, Gómez-Pérez, Juristo)](https://cdn.aaai.org/Symposia/Spring/1997/SS-97-06/SS97-06-005.pdf).
- University of Toronto. [Methodology for the Design and Evaluation of Ontologies (Grüninger, Fox)](https://www.eil.utoronto.ca/wp-content/uploads/enterprise-modelling/papers/gruninger-ijcai95.pdf).
- Ontology Engineering Group, UPM. [LOT: Linked Open Terms methodology](https://lot.linkeddata.es/).
- OBO Foundry. [OBO Foundry Principles overview](https://obofoundry.org/principles/fp-000-summary.html).
- BFO. [Basic Formal Ontology 2020, core (OWL)](https://purl.obolibrary.org/obo/bfo/2020/bfo-core.owl).
- BFO. [BFO 2.0 Specification and User Guide](https://raw.githubusercontent.com/BFO-ontology/BFO/master/docs/bfo2-reference/BFO2-Reference.pdf).
- OBO. [Information Artifact Ontology (OWL)](https://purl.obolibrary.org/obo/iao.owl).
- Stanford. [Protégé documentation, index page](https://protegeproject.github.io/protege/).
- OBO. [ROBOT documentation, index page](https://robot.obolibrary.org/).
- INCATools. [Ontology Development Kit README](https://raw.githubusercontent.com/INCATools/ontology-development-kit/master/README.md).
- Ontology Engineering Group, UPM. [OOPS! pitfall catalogue](https://oops.linkeddata.es/catalogue.jsp).
- OWLCS. [OWL API README](https://raw.githubusercontent.com/owlcs/owlapi/version5/README.md).
- Owlready2. [Owlready2 reasoning documentation](https://owlready2.readthedocs.io/en/latest/reasoning.html).
- RDFLib. [RDFLib documentation, index page](https://rdflib.readthedocs.io/en/stable/).
- Apache. [Apache Jena inference documentation](https://jena.apache.org/documentation/inference/).

## Language publications and specifications

The [collection register](kb/controlled-language/sources.jsonl) identifies the edition and publisher.

- Attempto project, University of Zurich (GitHub organization Attempto). [ACE-in-GF: Attempto Controlled English in Grammatical Framework (README of the grammar repository)](https://github.com/Attempto/ACE-in-GF).
- PLAIN, United States federal government; archive copy: University of North Texas Libraries web archive. [Federal Plain Language Guidelines, table of contents on plainlanguage.gov (web archive copy of 2012-10-07)](https://webarchive.library.unt.edu/web/20121007000429/http://www.plainlanguage.gov/howto/guidelines/bigdoc/TOC.cfm).
- ASD STEMG. [ASD-STE100 Frequently Asked Questions](https://www.asd-ste100.org/STE_faq.html).
- ASD (Aerospace, Security and Defence Industries Association of Europe), Simplified Technical English Maintenance Group (STEMG). [ASD-STE100 Simplified Technical English, Issue 9 (download and request page)](https://www.asd-ste100.org/STE_downloads.html).
- IANA (Internet Assigned Numbers Authority). [IANA Language Subtag Registry](https://www.iana.org/assignments/language-subtags-tags-extensions/).
- W3C OntoLex Community Group (site lexinfo.net). [LexInfo ontology (categories for OntoLex-Lemon, parts of speech included)](https://lexinfo.net/).
- W3C Ontology-Lexica Community Group. [OntoLex-Lemon core module (ontolex)](https://www.w3.org/2016/05/ontolex/).
- W3C Ontology-Lexica Community Group. [OntoLex-Lemon module Decomposition (decomp)](https://www.w3.org/2016/05/ontolex/).
- W3C Ontology-Lexica Community Group. [OntoLex-Lemon module Linguistic Metadata (lime)](https://www.w3.org/2016/05/ontolex/).
- W3C Ontology-Lexica Community Group. [Lexicon Model for Ontologies: Community Report, 10 May 2016](https://www.w3.org/2016/05/ontolex/).
- W3C Ontology-Lexica Community Group. [OntoLex-Lemon module Syntax and Semantics (synsem)](https://www.w3.org/2016/05/ontolex/).
- W3C Ontology-Lexica Community Group. [OntoLex-Lemon module Variation and Translation (vartrans)](https://www.w3.org/2016/05/ontolex/).
- IETF (Internet Engineering Task Force), RFC Editor. [Tags for Identifying Languages (RFC 5646, BCP 47)](https://www.rfc-editor.org/info/rfc5646).
- Bundesministerium der Justiz, portal "Gesetze im Internet" (unofficial consolidated text; the official text is the Bundesgesetzblatt). [Verordnung zur Schaffung barrierefreier Informationstechnik nach dem Behindertengleichstellungsgesetz (BITV 2.0), with Anlage 2 on explanations in Leichte Sprache](https://www.gesetze-im-internet.de/bitv_2_0/).
- Presidência da República, Brazil; Diário Oficial da União, Seção 1, 2025-11-17, página 1; file: copy of the Câmara dos Deputados (Legislação Informatizada, publicação original), the file states "Este texto não substitui o original publicado no Diário Oficial da União". [Lei nº 15.263, de 14 de novembro de 2025: Política Nacional de Linguagem Simples](https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2025/lei/l15263.htm).
- Departamento Nacional de Infraestrutura de Transportes (DNIT), Ouvidoria, Brazil. [Guia de Implementação da Política Nacional de Linguagem Simples no âmbito do DNIT (Lei Federal nº 15.263, de 14 de novembro de 2025)](https://www.gov.br/dnit/pt-br/composicao/orgaos-vinculados/ouvidoria/informativos).
- EAMT-CLAW 2003, Controlled Language Translation workshop; copy of the Machine Translation Archive in the ACL Anthology. [A controlled language at Airbus (L. Spaggiari, F. Beaujard, E. Cannesson)](https://aclanthology.org/www.mt-archive.info/CLT-2003-Spaggiari.pdf).
- Journées d'Analyse des Données Textuelles (JADT 2016); open archive HAL-SHS. [Analyse d'un corpus d'exigences pour améliorer la rédaction des spécifications de systèmes spatiaux au CNES (Maxime Warnier, Anne Condamines)](https://shs.hal.science/halshs-01379542v1).
- arXiv (preprint of the authors, CLLE-ERSS, CNRS and Université Toulouse 2 - Le Mirail, CNES). [Linguistic Analysis of Requirements of a Space Project and their Conformity with the Recommendations Proposed by a Controlled Natural Language (Anne Condamines, Maxime Warnier)](https://arxiv.org/abs/1406.1765).
- Société française des traducteurs, journal Traduire; copy in the open archive HAL-SHS. [Les langues contrôlées : une valeur ajoutée pour le traducteur (Richard Ryan)](https://shs.hal.science/halshs-00598892v1).
- Kaarel Kaljurand, Tobias Kuhn; arXiv preprint of Springer LNCS 7882 (ESWC 2013), pages 427 to 441, DOI 10.1007/978-3-642-38288-8_29. [A Multilingual Semantic Wiki Based on Attempto Controlled English and Grammatical Framework](https://arxiv.org/abs/1303.4293).
- Coordenação de Aperfeiçoamento de Pessoal de Nível Superior (CAPES), Brazil. [Cartilha: O uso da Linguagem Simples na CAPES. Como escrever textos claros](https://www.gov.br/capes/pt-br/centrais-de-conteudo/documentos).
- European Commission, Directorate-General for Translation; Publications Office of the European Union. [How to write clearly, German language version](https://op.europa.eu/en/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-de).
- European Commission, Directorate-General for Translation; Publications Office of the European Union. [How to write clearly](https://op.europa.eu/en/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-en).
- Commission européenne, Direction générale de la traduction; Office des publications de l'Union européenne. [Rédiger clairement](https://op.europa.eu/en/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-fr).
- European Commission, Directorate-General for Translation; Publications Office of the European Union. [How to write clearly, Italian language version](https://op.europa.eu/en/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-it).
- European Commission, Directorate-General for Translation; Publications Office of the European Union. [How to write clearly, Portuguese language version](https://op.europa.eu/en/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-pt).
- European Commission, Directorate-General for Translation; Office des publications de l'Union européenne. [Rédiger clairement](https://op.europa.eu/fr/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-fr).
- European Commission, Directorate-General for Translation; Publications Office of the European Union. [Klar und deutlich schreiben (German version of "How to write clearly")](https://op.europa.eu/de/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5).
- European Commission, Directorate-General for Translation; Publications Office of the European Union. [Escrever com clareza (Portuguese version of "How to write clearly")](https://op.europa.eu/pt/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5).
- Maxime Warnier; host: Attempto project, University of Zurich, site of CNL 2014. [Slides of Maxime Warnier at the Fourth Workshop on Controlled Natural Language (CNL 2014): controlled language for requirements at CNES](https://attempto.ifi.uzh.ch/site/cnl2014/).
- OSAPS (Office de surveillance de l'accessibilité des produits et services), Luxembourg. [Guide de rédaction en langage clair: Services bancaires](https://accessibilite-produits-services.public.lu/).

## Engineering source collection

The [collection register](kb/engineering/sources.jsonl) identifies the edition and publisher.

- Max-Planck-Institut für Nachhaltige Materialien GmbH / DAMASK developers. [DAMASK 3.1.0 How-to: Stress and strain](https://damask-multiphysics.org/dev/documentation/how-to_guides/stress-strain.html).
- CSC - IT Center for Science / Elmer FEM. [Elmer FEM test case RotatingBCNavier2D](https://github.com/ElmerCSC/elmerfem/tree/devel/fem/tests/RotatingBCNavier2D).
- FAA (Federal Aviation Administration). [International Aviation Safety Assessment Program](https://www.faa.gov/about/initiatives/iasa).
- LAMMPS developers / Sandia National Laboratories. [LAMMPS How-to: Peridynamics](https://docs.lammps.org/Howto_peri.html).
- IETF (Internet Engineering Task Force), RFC Editor. [Enhanced Mail System Status Codes](https://www.rfc-editor.org/info/rfc3463).
- IETF (Internet Engineering Task Force), RFC Editor. [The Syslog Protocol](https://www.rfc-editor.org/info/rfc5424).
- IETF (Internet Engineering Task Force), RFC Editor. [Problem Details for HTTP APIs](https://www.rfc-editor.org/info/rfc9457).
- NASA (National Aeronautics and Space Administration), Office of the Chief Engineer. [Software Engineering Handbook: SWE-050 Software Requirements](https://swehb.nasa.gov/).
- RAIC (Royal Architectural Institute of Canada). [Canadian Handbook of Practice for Architects, Chapter 6.1 Predesign](https://chop.raic.ca/chapter-6.1).
- RAIC (Royal Architectural Institute of Canada). [Canadian Handbook of Practice for Architects, Chapter 6.2 Schematic Design](https://chop.raic.ca/chapter-6.2).
- Semantic Versioning project (Tom Preston-Werner and contributors); file in the semver repository on GitHub, branch master. [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
- National Institute of Building Sciences, WBDG (Whole Building Design Guide). [Architectural Programming](https://legacy.wbdg.org/design-disciplines/architectural-programming).
- WBDG Commissioning Committee, National Institute of Building Sciences. [Commissioning Documents: Process, Contents, and Acceptance](https://legacy.wbdg.org/building-commissioning/commissioning-documents).
- CIDOC CRM Special Interest Group, ICOM International Committee for Documentation (CIDOC). [CIDOC Conceptual Reference Model (CIDOC CRM), RDFS encoding](https://cidoc-crm.org/versions-of-the-cidoc-crm).
- Tobin A. Driscoll and Richard J. Braun (web edition of the authors); print edition by SIAM. [Fundamentals of Numerical Computation (Tobin A. Driscoll, Richard J. Braun)](https://fncbook.com/).
- U.S. Department of Transportation, Federal Highway Administration. [Steel Bridge Design Handbook, index page of the volumes and design examples](https://www.fhwa.dot.gov/bridge/steel/pubs/hif16002/).
- U.S. Department of the Interior, National Park Service, Heritage Documentation Programs. [The Secretary of the Interior's Standards and Guidelines for Architectural and Engineering Documentation](https://www.nps.gov/subjects/heritagedocumentation/soi-standards-guidelines.htm).
- OpenSees, Pacific Earthquake Engineering Research Center (PEER), University of California, Berkeley. [OpenSees Examples Primer, Example 1.1: Truss Example (survey source document of the sub-domain structural-engineering)](https://opensees.berkeley.edu/OpenSees/manuals/ExamplesManual/HTML/854.htm).
- Big Ladder Software (HTML rendering of the EnergyPlus documentation of the U.S. Department of Energy; original LaTeX source: repository NatLabRockies/EnergyPlus). [EnergyPlus Engineering Reference: Conduction Through The Walls](https://bigladdersoftware.com/epx/docs/24-1/engineering-reference/).
- Big Ladder Software (HTML rendering of the EnergyPlus documentation of the U.S. Department of Energy; original LaTeX source: repository NatLabRockies/EnergyPlus, tag v24.1.0). [EnergyPlus Input Output Reference: Group - Simulation Parameters](https://bigladdersoftware.com/epx/docs/24-1/input-output-reference/).
- FHWA. [Systems Engineering for ITS: Requirements](https://ops.fhwa.dot.gov/seits/).
- Lawrence Berkeley National Laboratory. [Modelica Buildings: Buildings.ThermalZones.Detailed.Validation.BESTEST](https://simulationresearch.lbl.gov/modelica/).
- Canadian Register of Historic Places (administered by Parks Canada). [VIA Rail - Canadian National Railway Station, Churchill, Manitoba](https://www.historicplaces.ca/en/rep-reg/place-lieu.aspx?id=6727).
- Instituto Nacional de Antropología e Historia (INAH), Coordinación Nacional de Monumentos Históricos. [Monumentos históricos catalogados 2023-2025](https://www.datos.inah.gob.mx/datos-abiertos/monumentos-catalogados).
- Jamaica National Heritage Trust. [Mona Great House](https://www.jnht.gov.jm/site_mona_great_house.php).
- U.S. National Park Service, Heritage Documentation Programs. [HABS/HAER/HALS Collection](https://www.nps.gov/subjects/heritagedocumentation/collection.htm).
- Centro Internazionale di Studi di Architettura Andrea Palladio (CISA), Palladio Museum. [Architettura è scienza - Vincenzo Scamozzi (1548-1616)](https://www.palladiomuseum.org/it/mostre/scamozzi2003/itinerari/vicenza_prov).
- Centro Internazionale di Studi di Architettura Andrea Palladio (CISA), Palladio Museum. [Scopri le architetture di Vincenzo Scamozzi - Elenco opere](https://www.palladiomuseum.org/it/scamozzi/elenco).
- Région Auvergne-Rhône-Alpes, Inventaire général du patrimoine culturel. [Inventaire général du patrimoine culturel, Ferme (IA42002152)](https://patrimoine.auvergnerhonealpes.fr/dossier/IA42002152).
- Région Auvergne-Rhône-Alpes, Inventaire général du patrimoine culturel. [Inventaire général du patrimoine culturel, Ferme, La Grange Froide (IA42003356)](https://patrimoine.auvergnerhonealpes.fr/dossier/IA42003356).
- EDF R&D / Code_Aster. [SSNA302: Plaque circulaire simplement appuyée soumise à pression](https://code-aster.org/doc/v15/man_v/v6/v6.01.302.pdf).
- National Institute of Building Sciences, WBDG (Whole Building Design Guide). [Architectural Programming, Exhibit A: Space Requirements](https://legacy.wbdg.org/design-disciplines/architectural-programming).
- NASA (National Aeronautics and Space Administration), Office of Safety and Mission Assurance; copy on the NASA Langley SOMA server. [Software Assurance and Software Safety Standard](https://standards.nasa.gov/standard/NASA/NASA-STD-87398).

## Retrieval and model research

The [search study](docs/kb-search-research.md#sources) records the scope and evidence status for each comparison.

- SQLite FTS5 Extension. [Official reference](https://www.sqlite.org/fts5.html)
- SQLite Spellfix1 Virtual Table. [Official reference](https://www.sqlite.org/spellfix1.html)
- DuckDB Full-Text Search. [Official guide](https://duckdb.org/docs/current/guides/sql_features/full_text_search) · [extension reference](https://duckdb.org/docs/current/core_extensions/full_text_search)
- Tantivy Rust Search Library. [Crate documentation](https://docs.rs/crate/tantivy/latest)
- Tantivy Index Writer. [Crate API reference](https://docs.rs/tantivy/latest/tantivy/indexer/index.html)
- LanceDB Quickstart. [Official guide](https://lance.org/quickstart/)
- Lance Vector Index Format. [Official reference](https://lance.org/format/index/vector/)
- Lance Vector Search. [Official guide](https://lance.org/guide/vector_search/)
- FAISS Indexes. [Official FAISS index table](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes)
- FAISS Index Selection. [Official selection guide](https://github.com/facebookresearch/faiss/wiki/Guidelines-to-choose-an-index)
- Sentence Transformers Semantic Search. [Official guide](https://www.sbert.net/examples/sentence_transformer/applications/semantic-search/README.html)
- Sentence Transformers Retrieval Utilities. [Official API reference](https://www.sbert.net/docs/package_reference/util/retrieval.html)
- all-MiniLM-L6-v2 Model Card. [Sentence Transformers on Hugging Face](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
- bge-small-en-v1.5 Model Card. [BAAI on Hugging Face](https://huggingface.co/BAAI/bge-small-en-v1.5)
- Multilingual E5 Text Embeddings: A Technical Report. [Microsoft Research report](https://www.microsoft.com/en-us/research/publication/multilingual-e5-text-embeddings-a-technical-report/) · [Hugging Face model card](https://huggingface.co/intfloat/multilingual-e5-small)
- Sigmoid Loss for Language Image Pre-Training (SigLIP). [Google Research paper](https://arxiv.org/abs/2303.15343) · [SigLIP model repository](https://huggingface.co/google/siglip-base-patch16-224) · [model configuration](https://huggingface.co/google/siglip-base-patch16-224/blob/main/config.json)
- Learning Transferable Visual Models From Natural Language Supervision (CLIP). [OpenAI paper](https://arxiv.org/abs/2103.00020) · [OpenAI repository](https://github.com/openai/CLIP) · [Hugging Face ViT-B/32 configuration](https://huggingface.co/openai/clip-vit-base-patch32/blob/main/config.json)

## Client and installation references

The [multi-client reference list](installers/multiclient/REFERENCES.md) identifies the Agent Skills specification, installer and client documentation. The [CLI reference list](installers/codex-cli/REFERENCES.md) records the integration sources.
