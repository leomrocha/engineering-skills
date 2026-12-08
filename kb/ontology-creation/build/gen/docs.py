from common import doc, domain

# Domain tree: a domain is the field of use of a meaning.
domain('ontology-engineering', 'Ontology engineering')
domain('oe-methodology', 'Ontology development methodology', 'ontology-engineering')
domain('ont101', 'Ontology Development 101 guide', 'oe-methodology')
domain('gruninger-fox', 'Grüninger and Fox design and evaluation method', 'oe-methodology')
domain('lot', 'LOT methodology', 'oe-methodology')
domain('oe-quality', 'Ontology quality and evaluation', 'ontology-engineering')
domain('obo', 'OBO Foundry principles', 'oe-quality')
domain('oe-representation', 'Knowledge representation languages', 'ontology-engineering')
domain('rdf', 'RDF and RDF Schema', 'oe-representation')
domain('owl', 'OWL 2 Web Ontology Language', 'rdf')
domain('rules', 'Rule languages and rule reasoning', 'owl')
domain('oops', 'OOPS! pitfall catalogue for OWL ontologies', 'owl')
domain('sparql', 'SPARQL query language', 'rdf')
domain('shacl', 'SHACL shapes and validation', 'rdf')
domain('skos', 'SKOS knowledge organization systems', 'rdf')
domain('ontolex', 'OntoLex-Lemon lexicon model', 'rdf')
domain('prov', 'PROV-O provenance', 'rdf')
domain('dcat', 'DCAT data catalogues', 'prov')
domain('dcmi', 'DCMI metadata terms', 'rdf')
domain('oe-upper', 'Upper-level and mid-level ontologies', 'ontology-engineering')
domain('bfo', 'Basic Formal Ontology', 'oe-upper')
domain('iao', 'Information Artifact Ontology', 'bfo')
domain('oe-tooling', 'OWL ontology engineering software', 'owl')

W3C = 'W3C'
TR = 'W3C Technical Reports index https://www.w3.org/TR/ and the "Latest published version" link of the document'
doc('S001', 'standards/rdf11-concepts.html', W3C, 'RDF 1.1 Concepts and Abstract Syntax', 'W3C Recommendation 2014-02-25',
    'https://www.w3.org/TR/rdf11-concepts/', 'standard', 'rdf',
    'The document defines the abstract syntax of RDF: IRIs, literals, blank nodes, triples, graphs and datasets.',
    'https://www.w3.org/TR/rdf11-concepts/', TR)
doc('S002', 'standards/rdf12-concepts.html', W3C, 'RDF 1.2 Concepts and Abstract Syntax', 'W3C Candidate Recommendation Draft 2026-11-16',
    'https://www.w3.org/TR/rdf12-concepts/', 'standard draft', 'rdf',
    'The draft revises the RDF abstract syntax. It adds triple terms and directional language-tagged strings.',
    'https://www.w3.org/TR/rdf12-concepts/', TR)
doc('S003', 'standards/rdf11-semantics.html', W3C, 'RDF 1.1 Semantics', 'W3C Recommendation 2014-02-25',
    'https://www.w3.org/TR/rdf11-mt/', 'standard', 'rdf',
    'The document gives the model theory of RDF and RDFS and defines the entailment regimes for them.',
    'https://www.w3.org/TR/rdf11-mt/', TR)
doc('S004', 'standards/turtle.html', W3C, 'RDF 1.1 Turtle', 'W3C Recommendation 2014-02-25',
    'https://www.w3.org/TR/turtle/', 'standard', 'rdf',
    'The document defines Turtle, a text syntax for RDF graphs with prefixes and abbreviations.',
    'https://www.w3.org/TR/turtle/', TR)
doc('S005', 'standards/rdf-schema.html', W3C, 'RDF Schema 1.1', 'W3C Recommendation 2014-02-25',
    'https://www.w3.org/TR/rdf-schema/', 'standard', 'rdf',
    'The document defines the RDF Schema vocabulary for classes, properties, domains, ranges and labels.',
    'https://www.w3.org/TR/rdf-schema/', TR)
doc('S006', 'standards/owl2-overview.html', W3C, 'OWL 2 Web Ontology Language Document Overview (Second Edition)',
    'W3C Recommendation 2012-12-11', 'https://www.w3.org/TR/owl2-overview/', 'standard', 'owl',
    'The document introduces OWL 2 and lists its syntaxes, semantics and profiles.',
    'https://www.w3.org/TR/owl2-overview/', TR)
doc('S007', 'standards/owl2-primer.html', W3C, 'OWL 2 Web Ontology Language Primer (Second Edition)',
    'W3C Recommendation 2012-12-11', 'https://www.w3.org/TR/owl2-primer/', 'standard', 'owl',
    'The document explains the OWL 2 language with examples: classes, properties, individuals and axioms.',
    'https://www.w3.org/TR/owl2-primer/', TR)
doc('S008', 'standards/owl2-syntax.html', W3C, 'OWL 2 Web Ontology Language Structural Specification and Functional-Style Syntax (Second Edition)',
    'W3C Recommendation 2012-12-11', 'https://www.w3.org/TR/owl2-syntax/', 'standard', 'owl',
    'The document specifies the structure of OWL 2 ontologies and the functional-style syntax.',
    'https://www.w3.org/TR/owl2-syntax/', TR)
doc('S009', 'standards/owl2-profiles.html', W3C, 'OWL 2 Web Ontology Language Profiles (Second Edition)',
    'W3C Recommendation 2012-12-11', 'https://www.w3.org/TR/owl2-profiles/', 'standard', 'owl',
    'The document defines the OWL 2 EL, QL and RL profiles and the OWL 2 RL/RDF rules.',
    'https://www.w3.org/TR/owl2-profiles/', TR)
doc('S010', 'standards/owl2-direct-semantics.html', W3C, 'OWL 2 Web Ontology Language Direct Semantics (Second Edition)',
    'W3C Recommendation 2012-12-11', 'https://www.w3.org/TR/owl2-direct-semantics/', 'standard', 'owl',
    'The document gives the model-theoretic semantics of OWL 2 DL ontologies.',
    'https://www.w3.org/TR/owl2-direct-semantics/', TR)
doc('S011', 'standards/owl2-rdf-based-semantics.html', W3C, 'OWL 2 Web Ontology Language RDF-Based Semantics (Second Edition)',
    'W3C Recommendation 2012-12-11', 'https://www.w3.org/TR/owl2-rdf-based-semantics/', 'standard', 'owl',
    'The document gives the semantics of OWL 2 Full as an extension of RDF semantics.',
    'https://www.w3.org/TR/owl2-rdf-based-semantics/', TR)
doc('S012', 'standards/owl2-mapping-to-rdf.html', W3C, 'OWL 2 Web Ontology Language Mapping to RDF Graphs (Second Edition)',
    'W3C Recommendation 2012-12-11', 'https://www.w3.org/TR/owl2-mapping-to-rdf/', 'standard', 'owl',
    'The document maps OWL 2 structures to RDF triples and back.',
    'https://www.w3.org/TR/owl2-mapping-to-rdf/', TR)
doc('S013', 'standards/skos-reference.html', W3C, 'SKOS Simple Knowledge Organization System Reference', 'W3C Recommendation 2009-08-18',
    'https://www.w3.org/TR/skos-reference/', 'standard', 'skos',
    'The document defines the SKOS vocabulary for concept schemes, labels, notes, semantic relations and mappings.',
    'https://www.w3.org/TR/skos-reference/', TR)
doc('S014', 'standards/skos-primer.html', W3C, 'SKOS Simple Knowledge Organization System Primer', 'W3C Working Group Note 2009-08-18',
    'https://www.w3.org/TR/skos-primer/', 'note', 'skos',
    'The note explains with examples how to publish a thesaurus or classification with SKOS.',
    'https://www.w3.org/TR/skos-primer/', TR)
doc('S015', 'standards/ontolex-lemon.html', 'W3C Ontology-Lexica Community Group', 'Lexicon Model for Ontologies: Community Report',
    'Final Community Group Report 2016-05-10', 'https://www.w3.org/2016/05/ontolex/', 'community report', 'ontolex',
    'The report defines the OntoLex-Lemon model that links lexical entries, forms and senses to ontology entities.',
    'https://www.w3.org/community/ontolex/', 'Community group page of the OntoLex group; new reports are listed there')
doc('S016', 'standards/shacl.html', W3C, 'Shapes Constraint Language (SHACL)', 'W3C Recommendation 2017-07-20',
    'https://www.w3.org/TR/shacl/', 'standard', 'shacl',
    'The document defines SHACL for the validation of RDF graphs against shapes, with a validation report.',
    'https://www.w3.org/TR/shacl/', TR)
doc('S017', 'standards/shacl-af.html', W3C, 'SHACL Advanced Features', 'W3C Working Group Note, edition to check',
    'https://www.w3.org/TR/shacl-af/', 'note', 'shacl',
    'The note adds SHACL rules, node expressions and functions to SHACL.',
    'https://www.w3.org/TR/shacl-af/', TR)
doc('S018', 'standards/sparql11-query.html', W3C, 'SPARQL 1.1 Query Language', 'W3C Recommendation 2013-03-21',
    'https://www.w3.org/TR/sparql11-query/', 'standard', 'sparql',
    'The document defines the SPARQL query language for RDF: graph patterns, solution modifiers and query forms.',
    'https://www.w3.org/TR/sparql11-query/', TR)
doc('S019', 'standards/sparql11-entailment.html', W3C, 'SPARQL 1.1 Entailment Regimes', 'W3C Recommendation 2013-03-21',
    'https://www.w3.org/TR/sparql11-entailment/', 'standard', 'sparql',
    'The document defines how SPARQL basic graph patterns are evaluated under RDF, RDFS, OWL and RIF entailment.',
    'https://www.w3.org/TR/sparql11-entailment/', TR)
doc('S020', 'standards/swrl.html', W3C, 'SWRL: A Semantic Web Rule Language Combining OWL and RuleML', 'W3C Member Submission 2004-05-21',
    'https://www.w3.org/submission/SWRL/', 'member submission', 'rules',
    'The submission proposes Horn-like rules over OWL classes and properties, with built-ins.',
    'https://www.w3.org/submission/SWRL/', 'W3C Member Submission page; no new edition expected')
doc('S021', 'standards/prov-o.html', W3C, 'PROV-O: The PROV Ontology', 'W3C Recommendation 2013-04-30',
    'https://www.w3.org/TR/prov-o/', 'standard', 'prov',
    'The document defines the PROV ontology of entities, activities and agents for provenance records.',
    'https://www.w3.org/TR/prov-o/', TR)
doc('S022', 'standards/vocab-dcat-3.html', W3C, 'Data Catalog Vocabulary (DCAT) - Version 3', 'W3C Recommendation 2024-08-22',
    'https://www.w3.org/TR/vocab-dcat-3/', 'standard', 'dcat',
    'The document defines DCAT for catalogues, datasets, distributions, data services and versions.',
    'https://www.w3.org/TR/vocab-dcat/', TR)
doc('S023', 'standards/dcmi-terms.html', 'DCMI', 'DCMI Metadata Terms', '2020-01-20',
    'https://www.dublincore.org/specifications/dublin-core/dcmi-terms/', 'specification', 'dcmi',
    'The document lists the DCMI metadata terms: properties, classes, encoding schemes and the DCMI type vocabulary.',
    'https://www.dublincore.org/specifications/dublin-core/dcmi-terms/', 'Publisher page; the release date is stated on the page')
doc('S024', 'methods/ontology101.pdf', 'Stanford University', 'Ontology Development 101: A Guide to Creating Your First Ontology',
    '2001', 'https://protege.stanford.edu/publications/ontology_development/ontology101.pdf', 'method guide', 'ont101',
    'The guide gives an iterative seven-step process and modelling rules for classes, slots and instances.',
    'https://protege.stanford.edu/publications/ontology_development/ontology101.pdf', 'Static publication; no new edition expected',
    'application/pdf')
doc('S025', 'methods/methontology-1997.pdf', 'AAAI', 'METHONTOLOGY: From Ontological Art Towards Ontological Engineering',
    'AAAI Spring Symposium SS-97-06, 1997', 'https://cdn.aaai.org/Symposia/Spring/1997/SS-97-06/SS97-06-005.pdf',
    'method paper', 'oe-methodology',
    'The paper lists the activities of ontology development, proposes a life cycle of evolving prototypes and the METHONTOLOGY method.',
    'https://cdn.aaai.org/Symposia/Spring/1997/SS-97-06/SS97-06-005.pdf', 'Static publication; no new edition expected',
    'application/pdf')
doc('S026', 'methods/gruninger-fox-1995.pdf', 'University of Toronto', 'Methodology for the Design and Evaluation of Ontologies',
    'IJCAI-95 Workshop on Basic Ontological Issues in Knowledge Sharing, 1995',
    'https://www.eil.utoronto.ca/wp-content/uploads/enterprise-modelling/papers/gruninger-ijcai95.pdf', 'method paper', 'gruninger-fox',
    'The paper derives ontology requirements from motivating scenarios and competency questions and evaluates them with completeness theorems.',
    'https://www.eil.utoronto.ca/wp-content/uploads/enterprise-modelling/papers/gruninger-ijcai95.pdf',
    'Static publication; no new edition expected', 'application/pdf')
doc('S027', 'methods/lot-methodology.html', 'Ontology Engineering Group, UPM', 'LOT: Linked Open Terms', 'web page retrieved 2026-12-07',
    'https://lot.linkeddata.es/', 'method web page', 'lot',
    'The page describes the LOT workflows: requirements specification, implementation, publication and maintenance.',
    'https://lot.linkeddata.es/', 'Web page; the footer states the latest revision month')
doc('S028', 'methods/obo-principles.html', 'OBO Foundry', 'Principles: Overview', 'web page retrieved 2026-12-07',
    'https://obofoundry.org/principles/fp-000-summary.html', 'principles web page', 'obo',
    'The page summarizes the OBO Foundry principles for open, versioned and well-defined ontologies.',
    'https://github.com/OBOFoundry/OBOFoundry.github.io/commits/master/principles', 'Commit history of the page source')
doc('S029', 'upper-ontologies/bfo-2020.owl', 'BFO', 'Basic Formal Ontology 2020 (core)', 'versionIRI http://purl.obolibrary.org/obo/bfo/2020/bfo-core.owl',
    'https://purl.obolibrary.org/obo/bfo/2020/bfo-core.owl', 'ontology file', 'bfo',
    'The file holds the classes and relations of the BFO 2020 upper-level ontology.',
    'https://github.com/BFO-ontology/BFO-2020/releases', 'GitHub releases of the BFO-2020 repository', 'application/rdf+xml')
doc('S030', 'upper-ontologies/bfo2-reference.pdf', 'BFO', 'BFO 2.0 Specification and User Guide', '2.0',
    'https://raw.githubusercontent.com/BFO-ontology/BFO/master/docs/bfo2-reference/BFO2-Reference.pdf', 'specification', 'bfo',
    'The guide explains the BFO 2.0 categories and relations with elucidations and axioms.',
    'https://github.com/BFO-ontology/BFO/commits/master/docs/bfo2-reference', 'Commit history of the document', 'application/pdf')
doc('S031', 'upper-ontologies/iao.owl', 'OBO', 'Information Artifact Ontology', 'versionIRI http://purl.obolibrary.org/obo/iao/2026-03-30/iao.owl',
    'https://purl.obolibrary.org/obo/iao.owl', 'ontology file', 'iao',
    'The file holds the classes, relations and annotation properties of the Information Artifact Ontology.',
    'https://github.com/information-artifact-ontology/IAO/releases', 'GitHub releases of the IAO repository', 'application/rdf+xml')
doc('S032', 'tools/protege-docs.html', 'Stanford University', 'Protégé documentation', 'web page retrieved 2026-12-07',
    'https://protegeproject.github.io/protege/', 'tool documentation', 'oe-tooling',
    'The page indexes the documentation of the Protégé ontology editor.',
    'https://github.com/protegeproject/protege/releases', 'GitHub releases of Protégé')
doc('S033', 'tools/robot.html', 'OBO', 'ROBOT documentation', 'web page retrieved 2026-12-07',
    'https://robot.obolibrary.org/', 'tool documentation', 'oe-tooling',
    'The page indexes the commands of ROBOT, a command-line tool for ontology release work.',
    'https://github.com/ontodev/robot/releases', 'GitHub releases of ROBOT')
doc('S034', 'tools/odk-readme.md', 'INCATools', 'Ontology Development Kit README', 'branch master retrieved 2026-12-07',
    'https://raw.githubusercontent.com/INCATools/ontology-development-kit/master/README.md', 'tool documentation', 'oe-tooling',
    'The README describes the Ontology Development Kit for setting up and releasing ontology repositories.',
    'https://github.com/INCATools/ontology-development-kit/releases', 'GitHub releases of the ODK', 'text/markdown')
doc('S035', 'tools/oops-catalogue.html', 'Ontology Engineering Group, UPM', 'OOPS! Pitfall Catalogue', 'web page retrieved 2026-12-07',
    'https://oops.linkeddata.es/catalogue.jsp', 'pitfall catalogue', 'oops',
    'The page lists 41 ontology modelling pitfalls with a description and an importance level.',
    'https://oops.linkeddata.es/catalogue.jsp', 'Web page; the footer states the latest revision month')
doc('S036', 'tools/owlapi-readme.md', 'OWLCS', 'OWL API README', 'branch version5 retrieved 2026-12-07',
    'https://raw.githubusercontent.com/owlcs/owlapi/version5/README.md', 'tool documentation', 'oe-tooling',
    'The README describes the OWL API, a Java library to read, write and change OWL ontologies.',
    'https://github.com/owlcs/owlapi/releases', 'GitHub releases of the OWL API', 'text/markdown')
doc('S037', 'tools/owlready2-reasoning.html', 'Owlready2', 'Owlready2 documentation: Reasoning', 'latest, retrieved 2026-12-07',
    'https://owlready2.readthedocs.io/en/latest/reasoning.html', 'tool documentation', 'oe-tooling',
    'The page explains how Owlready2 calls a reasoner, classifies classes and reports inconsistencies.',
    'https://pypi.org/project/owlready2/#history', 'Release history on PyPI')
doc('S038', 'tools/rdflib-docs.html', 'RDFLib', 'RDFLib documentation', 'stable, retrieved 2026-12-07',
    'https://rdflib.readthedocs.io/en/stable/', 'tool documentation', 'oe-tooling',
    'The page indexes the documentation of RDFLib, a Python library for RDF graphs, parsers and SPARQL.',
    'https://pypi.org/project/rdflib/#history', 'Release history on PyPI')
doc('S039', 'tools/jena-inference.html', 'Apache Software Foundation', 'Apache Jena: Reasoners and rule engines', 'web page retrieved 2026-12-07',
    'https://jena.apache.org/documentation/inference/', 'tool documentation', 'rules',
    'The page describes the inference subsystem of Apache Jena: RDFS and OWL reasoners and a generic rule engine.',
    'https://jena.apache.org/download/', 'Download page with the current release')
