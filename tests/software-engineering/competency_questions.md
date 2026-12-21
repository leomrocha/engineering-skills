# Competency questions: software engineering knowledge base

These questions define the acceptance tests of the software engineering knowledge base in the SQLite knowledge base. Each competency query of the competency query file cites a question ID. The expected answers state the technical items as the sources state them.

## Sources

The source IDs are the IDs of the candidate source list of the software engineering knowledge base (`kb/software-engineering/`). Each source is one page of the site Principles of Data Engineering. Each row gives the title, edition and URI.

| ID | Title | Edition | URI |
|---|---|---|---|
| SE-PDE-DOCS--FOUNDATIONS--WHAT-IS-DATA | What is data? | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/foundations/what-is-data/ |
| SE-PDE-DOCS--FOUNDATIONS--WHAT-IS-DATA-ENGINEERING | What is data engineering? | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/foundations/what-is-data-engineering/ |
| SE-PDE-DOCS--FOUNDATIONS--THE-PRINCIPLES-OF-DATA-ENGINEERING | The principles of data engineering | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/foundations/the-principles-of-data-engineering/ |
| SE-PDE-DOCS--CREATING-INFORMATION--MAPPING-THE-DATA-WORLD | Mapping the data world | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/creating-information/mapping-the-data-world/ |
| SE-PDE-DOCS--CREATING-INFORMATION--ENTITY-PROCESSING | Entity processing | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/creating-information/entity-processing/ |
| SE-PDE-DOCS--CREATING-INFORMATION--MEANINGFUL-FRAGMENTS | Meaningful fragments | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/creating-information/meaningful-fragments/ |
| SE-PDE-DOCS--PRESENTING-INSIGHTS--AFFORDANCE | Affordance | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/presenting-insights/affordance/ |
| SE-PDE-DOCS--PRESENTING-INSIGHTS--ANTICIPATING-QUESTIONS | Anticipating questions | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/presenting-insights/anticipating-questions/ |
| SE-PDE-DOCS--QUALITY-RELIABILITY--CI-CD | CI/CD | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/quality-reliability/ci-cd/ |
| SE-PDE-DOCS--QUALITY-RELIABILITY--FAULT-TOLERANCE | Fault tolerance | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/quality-reliability/fault-tolerance/ |
| SE-PDE-DOCS--QUALITY-RELIABILITY--TESTS-AND-ASSUMPTIONS | Tests and assumptions | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/quality-reliability/tests-and-assumptions/ |
| SE-PDE-DOCS--EFFICIENT-STABLE-PIPELINE--LOAD-MECHANICS | Load mechanics | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/efficient-stable-pipeline/load-mechanics/ |
| SE-PDE-DOCS--JUDGEMENT-UNDER-AMBIGUITY--WORKING-WITH-STAKEHOLDERS | Working with stakeholders | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/judgement-under-ambiguity/working-with-stakeholders/ |
| SE-PDE-DOCS--JUDGEMENT-UNDER-AMBIGUITY--WHEN-THINGS-GO-WRONG | When things go wrong | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/judgement-under-ambiguity/when-things-go-wrong/ |
| SE-PDE-DOCS--JUDGEMENT-UNDER-AMBIGUITY--CLOSING-ESSAY-HALLMARKS-OF-QUALITY | Closing essay: Hallmarks of quality | web page read on 2026-12-21 | https://principlesofdataengineering.org/docs/judgement-under-ambiguity/closing-essay-hallmarks-of-quality/ |
| SE-PDE-CONTRACT | The data engineering contract | web page read on 2026-12-21 | https://principlesofdataengineering.org/contract/ |
| SE-PDE-CONTRACT--SURVEY | How tools meet the contract | web page read on 2026-12-21 | https://principlesofdataengineering.org/contract/survey/ |
| SE-PDE-THEORY | Towards a theory of data engineering | web page read on 2026-12-21 | https://principlesofdataengineering.org/theory/ |

## Fields

1. **ID:** stable identifier `CQ-SE-NN`. The competency queries and the expectation file cite it.
2. **Level:** `L1` is a lookup of stored records. `L2` needs the answer of another question, a join over several records, a transitive closure or a rule.
3. **Question:** the competency question that the knowledge base must answer.
4. **Expected answer:** the answer as the source states it. It is the acceptance value of the competency query.
5. **Source:** source ID and locator. A locator of an HTML file gives the file, the heading text of the section and the line of the source file. A "Key ideas" section starts with the bold paragraph "Key ideas" of the page.

## Foundations

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-SE-01 | L1 | How does Principles of Data Engineering define data? | Data is a fragment of reality captured by process. | SE-PDE-DOCS--FOUNDATIONS--WHAT-IS-DATA, `docs--foundations--what-is-data.html` section "The central premise", line 329 |
| CQ-SE-02 | L1 | What is the aim of data engineering? | first sight, then insight | SE-PDE-DOCS--FOUNDATIONS--WHAT-IS-DATA-ENGINEERING, `docs--foundations--what-is-data-engineering.html` section "Sight and insight", line 326 |
| CQ-SE-03 | L1 | Which three characteristics make the fluid nature of data engineering? | the availability of easy substitutes, the open-endedness of the search, the ambiguity of aim | SE-PDE-DOCS--FOUNDATIONS--WHAT-IS-DATA-ENGINEERING, `docs--foundations--what-is-data-engineering.html` section "The fluid nature of data engineering", lines 352, 354, 355, 356 and 358 |
| CQ-SE-04 | L1 | What is the enemy of data engineering? | shallow curation | SE-PDE-DOCS--FOUNDATIONS--WHAT-IS-DATA-ENGINEERING, `docs--foundations--what-is-data-engineering.html` section "The enemy of data engineering", line 364 |
| CQ-SE-05 | L1 | Which principles of data engineering does the book state? | expressive entities, meaningful fragments, affordance, anticipate errors, proportionate change, illuminate ambiguity, root cause | SE-PDE-DOCS--FOUNDATIONS--THE-PRINCIPLES-OF-DATA-ENGINEERING, `docs--foundations--the-principles-of-data-engineering.html` section "The principles", lines 348 to 354; section "Key ideas", line 375 |
| CQ-SE-06 | L2 | Which principle does the part Quality & reliability of the book develop, and how does the book state that principle? | anticipate errors: "Instead of stopping with what works now, anticipate errors that may occur." The part Quality & reliability develops anticipate errors (line 364), and the principle list states it (line 351). | SE-PDE-DOCS--FOUNDATIONS--THE-PRINCIPLES-OF-DATA-ENGINEERING, `docs--foundations--the-principles-of-data-engineering.html` section "The rest of the book", line 364; section "The principles", line 351 |

## Creating information

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-SE-07 | L1 | What is a meaningful fragment? | a narrow table with a specific informational purpose | SE-PDE-DOCS--CREATING-INFORMATION--MEANINGFUL-FRAGMENTS, `docs--creating-information--meaningful-fragments.html` section "Key ideas", line 1050 |
| CQ-SE-08 | L1 | Which three passes does entity processing apply? | filter, map, reduce | SE-PDE-DOCS--CREATING-INFORMATION--ENTITY-PROCESSING, `docs--creating-information--entity-processing.html` section "Key ideas", line 709 |
| CQ-SE-09 | L2 | Which passes apply to an immutable business entity? | filter, map, reduce. Immutable entities lead to entity processing (`docs--creating-information--mapping-the-data-world.html` line 416), and the three passes of entity processing are filter, map and reduce (CQ-SE-08). | SE-PDE-DOCS--CREATING-INFORMATION--MAPPING-THE-DATA-WORLD, `docs--creating-information--mapping-the-data-world.html` section "Key ideas", line 416; SE-PDE-DOCS--CREATING-INFORMATION--ENTITY-PROCESSING, `docs--creating-information--entity-processing.html` section "Key ideas", lines 707 and 709 |

## Presenting insights

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-SE-10 | L1 | What is affordance? | the idea that a well-designed object shows how it should be used. Its opposite is a technical manual, and it is always contextual to the user. | SE-PDE-DOCS--PRESENTING-INSIGHTS--AFFORDANCE, `docs--presenting-insights--affordance.html` section "Key ideas", line 368 |
| CQ-SE-11 | L1 | Which three planning artefacts does the chapter Anticipating questions name? | the linear process diagram, the cumulative information diagram, the chronological bus | SE-PDE-DOCS--PRESENTING-INSIGHTS--ANTICIPATING-QUESTIONS, `docs--presenting-insights--anticipating-questions.html` section "Key ideas", line 1034 |

## Quality and reliability

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-SE-12 | L1 | Which three kinds of fault does the chapter Fault tolerance name? | uniqueness faults, existence faults, stability faults | SE-PDE-DOCS--QUALITY-RELIABILITY--FAULT-TOLERANCE, `docs--quality-reliability--fault-tolerance.html` section "Key ideas", lines 773, 774 and 775 |
| CQ-SE-13 | L1 | What does a test detect, and what does a monitored assumption detect? | Tests detect failures in implemented logic. Monitored assumptions detect changes that make the logic unsafe. | SE-PDE-DOCS--QUALITY-RELIABILITY--TESTS-AND-ASSUMPTIONS, `docs--quality-reliability--tests-and-assumptions.html` section "Key ideas", lines 1115 and 1116 |

## Efficient and stable pipeline

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-SE-14 | L1 | Which steps make the standard load pattern? | stage, check, apply | SE-PDE-DOCS--EFFICIENT-STABLE-PIPELINE--LOAD-MECHANICS, `docs--efficient-stable-pipeline--load-mechanics.html` section "Key ideas", line 1200 |
| CQ-SE-15 | L2 | Which principle does the part Efficient & stable pipeline of the book develop, and how does the essay Towards a theory of data engineering state it? | proportionate change: "When little changes in business reality, little should change in the data pipeline." The part Efficient & stable pipeline develops proportionate change (principles page line 365), and the essay states proportionate change (theory page line 87). | SE-PDE-DOCS--FOUNDATIONS--THE-PRINCIPLES-OF-DATA-ENGINEERING, `docs--foundations--the-principles-of-data-engineering.html` section "The rest of the book", line 365; SE-PDE-THEORY, `theory.html` section "Starting over with every technology", line 87 |

## Judgement under ambiguity

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-SE-16 | L1 | Which four steps of troubleshooting does the chapter When things go wrong name? | canvass the symptoms, identify the trigger, diagnose the root cause, check the final effect | SE-PDE-DOCS--JUDGEMENT-UNDER-AMBIGUITY--WHEN-THINGS-GO-WRONG, `docs--judgement-under-ambiguity--when-things-go-wrong.html` section "Key ideas", line 553 |
| CQ-SE-17 | L1 | Which seven engagement principles does the chapter Working with stakeholders name? | Focus on trust, Lead by listening, Own the business intent, Anchor a vision, Gather around the solution, Design for workflows, Spot the 20% | SE-PDE-DOCS--JUDGEMENT-UNDER-AMBIGUITY--WORKING-WITH-STAKEHOLDERS, `docs--judgement-under-ambiguity--working-with-stakeholders.html` section "Key ideas", lines 930 and 932 to 938 |
| CQ-SE-18 | L2 | Which aspect of quality of the closing essay Hallmarks of quality holds anticipating errors, and which part of the book develops the principle anticipate errors? | Error handling; Quality & reliability. The essay lists anticipating errors, thoughtful unit-tests and monitoring assumptions under error handling (lines 403 and 404), and the part Quality & reliability develops anticipate errors (CQ-SE-06). | SE-PDE-DOCS--JUDGEMENT-UNDER-AMBIGUITY--CLOSING-ESSAY-HALLMARKS-OF-QUALITY, `docs--judgement-under-ambiguity--closing-essay-hallmarks-of-quality.html` section "Error handling", lines 403 and 404; SE-PDE-DOCS--FOUNDATIONS--THE-PRINCIPLES-OF-DATA-ENGINEERING, `docs--foundations--the-principles-of-data-engineering.html` section "The rest of the book", line 364 |

## Data engineering contract, survey and theory

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-SE-19 | L1 | In which four sheets does the data engineering contract set out its specification? | Tables, Files, Pipelines, Tests and assumptions | SE-PDE-CONTRACT, `contract.html` section "An open specification", line 249 |
| CQ-SE-20 | L1 | Which expectation of the data engineering contract does no tool of the survey provide? | 5. Abort when changed rows exceed a threshold (0 of 14) | SE-PDE-CONTRACT--SURVEY, `contract--survey.html` section "Summary", lines 218 to 221 |
| CQ-SE-21 | L1 | Which three statements does the essay Towards a theory of data engineering give as statements about data engineering, not about a technology? | Correspondence: a primary key holds the relationship between a data record and business reality. Proportionate change: when little changes in business reality, little should change in the data pipeline. Fidelity of environments: development is a shadow of production. | SE-PDE-THEORY, `theory.html` section "Starting over with every technology", lines 83, 87, 91 and 94 |
| CQ-SE-22 | L2 | Which Kimball subsystem does the data engineering contract name as the source of the expectation "Write only the rows that changed", and which tool of the survey provides that expectation in full? | change data capture; Oracle. The contract gives change data capture as the source (`contract.html` line 205), and the survey lists Oracle as the only tool in full (`contract--survey.html` lines 230 and 231). | SE-PDE-CONTRACT, `contract.html` section "Fifteen expectations", line 205; SE-PDE-CONTRACT--SURVEY, `contract--survey.html` section "Summary", lines 230 and 231 |
| CQ-SE-23 | L2 | Which sources in Kimball does the data engineering contract give for the expectations that dbt provides in full? | 6. Block unplanned rebuilds: no source in Kimball. 12. Run loads in dependency order: the job scheduler; lineage and dependency. 13. Control how a failure propagates: the job scheduler; problem escalation. 15. Run data tests and keep failing rows: quality screens. The survey lists dbt in full for expectations 6, 12, 13 and 15. | SE-PDE-CONTRACT--SURVEY, `contract--survey.html` section "Summary", lines 225, 261, 267 and 279; SE-PDE-CONTRACT, `contract.html` section "Fifteen expectations", lines 204, 210, 211, 213 and 215 |
| CQ-SE-24 | L2 | Which statement of the essay Towards a theory of data engineering does the chapter CI/CD name as the principle of CI/CD in data engineering, and over which three items does the chapter state it? | Fidelity of environments ("Development is a shadow of production"); of code, of data, and of infrastructure. The essay states fidelity of environments (CQ-SE-21), and the chapter CI/CD states "Dev is a shadow of prod" and the fidelity of environments as the principle of CI/CD. | SE-PDE-THEORY, `theory.html` section "Starting over with every technology", line 91; SE-PDE-DOCS--QUALITY-RELIABILITY--CI-CD, `docs--quality-reliability--ci-cd.html` section "Key ideas", lines 417 and 419 |
