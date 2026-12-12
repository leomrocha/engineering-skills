# Competency questions: controlled language knowledge base

These questions define the acceptance tests of the controlled language knowledge base in the SQLite knowledge base. Each competency query of `controlled_language_competency_queries.sql` cites a question ID. The expected answers state the technical items as the sources state them.

## Sources

The source IDs are the IDs of the candidate source lists of the controlled language knowledge base (`kb/controlled-language/`). Each row gives the title, edition and URI.

| ID | Title | Edition | URI |
|---|---|---|---|
| CL-1-STE100-FAQ | ASD-STE100 Frequently Asked Questions | page read on 2026-12-12 | https://www.asd-ste100.org/STE_faq.html |
| CL-2-LEX-ONTOLEX-LIME | OntoLex-Lemon module Linguistic Metadata (lime) | Version 1.1, issued 2016-01-10 | https://www.w3.org/ns/lemon/lime.owl |
| CL-2-LEX-ONTOLEX-VARTRANS | OntoLex-Lemon module Variation and Translation (vartrans) | Version 1.1, issued 2016-01-10 | https://www.w3.org/ns/lemon/vartrans.owl |

## Fields

1. **ID:** stable identifier `CQ-CL-NN`. The competency queries and the expectation file cite it.
2. **Level:** `L1` is a lookup of stored records. `L2` needs the answer of another question, a join over several records, a transitive closure or a rule.
3. **Question:** the competency question that the knowledge base must answer.
4. **Expected answer:** the answer as the source states it. It is the acceptance value of the competency query.
5. **Source:** source ID and locator. A locator of an OWL file or an HTML file gives the line of the source file.

## Lexicon model: module lime

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-CL-01 | L1 | Which class does the lime module of OntoLex-Lemon declare as the rdfs:domain of the property lime:entry? | `http://www.w3.org/ns/lemon/lime#Lexicon` | CL-2-LEX-ONTOLEX-LIME, `lime.owl` lines 136 and 153 |
| CQ-CL-02 | L1 | Which class does the lime module of OntoLex-Lemon declare as the rdfs:range of the property lime:entry? | `http://www.w3.org/ns/lemon/ontolex#LexicalEntry` | CL-2-LEX-ONTOLEX-LIME, `lime.owl` lines 136 and 154 |
| CQ-CL-03 | L1 | Which datatype does the lime module of OntoLex-Lemon declare as the rdfs:range of the property lime:language? | `http://www.w3.org/2001/XMLSchema#language` | CL-2-LEX-ONTOLEX-LIME, `lime.owl` lines 460 and 476 |
| CQ-CL-04 | L1 | Which named class does the lime module of OntoLex-Lemon declare as a direct superclass of lime:Lexicon? | `http://rdfs.org/ns/void#Dataset` | CL-2-LEX-ONTOLEX-LIME, `lime.owl` lines 773 and 784 |
| CQ-CL-05 | L1 | Which properties with the prefix lime: does the lime module of OntoLex-Lemon declare as functional properties (owl:FunctionalProperty)? | lexicon dataset, reference dataset, resource type | CL-2-LEX-ONTOLEX-LIME, `lime.owl` lines 170, 171, 258, 259, 288 and 290 |
| CQ-CL-06 | L1 | Does the lime module of OntoLex-Lemon declare the property lime:entry a functional property (owl:FunctionalProperty)? | no | CL-2-LEX-ONTOLEX-LIME, `lime.owl` lines 136, 153 and 154 |

## Lexicon model: module vartrans

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-CL-07 | L1 | Which named class does the vartrans module of OntoLex-Lemon declare as the direct superclass of vartrans:Translation? | `http://www.w3.org/ns/lemon/vartrans#SenseRelation` | CL-2-LEX-ONTOLEX-VARTRANS, `vartrans.owl` lines 469 and 481 |
| CQ-CL-08 | L2 | Which named classes with the prefix vartrans: are direct or indirect superclasses of vartrans:TerminologicalRelation? | `http://www.w3.org/ns/lemon/vartrans#SenseRelation`, `http://www.w3.org/ns/lemon/vartrans#LexicoSemanticRelation` | CL-2-LEX-ONTOLEX-VARTRANS, `vartrans.owl` lines 446, 458, 416 and 428 |
| CQ-CL-09 | L1 | Which property does the vartrans module of OntoLex-Lemon declare as the direct super-property of vartrans:translation? | `http://www.w3.org/ns/lemon/vartrans#senseRel` | CL-2-LEX-ONTOLEX-VARTRANS, `vartrans.owl` lines 292 and 308 |
| CQ-CL-10 | L1 | Does the vartrans module of OntoLex-Lemon declare the property vartrans:translatableAs a symmetric property (owl:SymmetricProperty)? | yes | CL-2-LEX-ONTOLEX-VARTRANS, `vartrans.owl` lines 261 and 262 |
| CQ-CL-11 | L1 | How many direct sub-properties of vartrans:relates does the vartrans module of OntoLex-Lemon declare? | 2: `vartrans:source` and `vartrans:target` | CL-2-LEX-ONTOLEX-VARTRANS, `vartrans.owl` lines 195, 212, 219 and 236 |
| CQ-CL-12 | L2 | Which class with the prefix vartrans: is an rdfs:domain of the property vartrans:source, through the domain of its super-property? | `http://www.w3.org/ns/lemon/vartrans#LexicoSemanticRelation`. `vartrans:source` is a sub-property of `vartrans:relates`, and `vartrans:relates` has this domain (OWL 2 RL rule `scm-dom2`). | CL-2-LEX-ONTOLEX-VARTRANS, `vartrans.owl` lines 195, 212, 147 and 159 |

## ASD-STE100 Simplified Technical English

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-CL-13 | L1 | Which two parts does ASD-STE100 Simplified Technical English (STE) have? | writing rules (part 1), controlled dictionary (part 2) | CL-1-STE100-FAQ, `asd-ste100-faq.html` lines 196 and 203 |
| CQ-CL-14 | L1 | How many parts does ASD-STE100 Simplified Technical English (STE) have? | 2 | CL-1-STE100-FAQ, `asd-ste100-faq.html` lines 196 and 203 |
| CQ-CL-15 | L1 | Which word does STE use instead of begin, commence, initiate or originate? | start | CL-1-STE100-FAQ, `asd-ste100-faq.html` line 204 |
| CQ-CL-16 | L1 | Which group maintains the STE standard? | ASD Simplified Technical English Maintenance Group (STEMG), a working group of ASD | CL-1-STE100-FAQ, `asd-ste100-faq.html` lines 490 and 496 |
| CQ-CL-17 | L1 | Which association owns the ASD-STE100 standard? | Aerospace, Security and Defence Industries Association of Europe (ASD, formerly AECMA) | CL-1-STE100-FAQ, `asd-ste100-faq.html` lines 213 and 220 |
| CQ-CL-18 | L1 | Does STE use the imperative form of the verb in procedural texts? | yes | CL-1-STE100-FAQ, `asd-ste100-faq.html` lines 373 and 380 |
| CQ-CL-19 | L1 | Does STE forbid passive sentences in procedures? | yes. Procedures must not be narrative and must not use passive sentences. | CL-1-STE100-FAQ, `asd-ste100-faq.html` lines 373 and 380 |
| CQ-CL-20 | L1 | With which part of speech does STE approve the word check? | noun. STE approves `check` only as a noun ("do a check"), not as a verb. | CL-1-STE100-FAQ, `asd-ste100-faq.html` line 425 |
| CQ-CL-21 | L1 | On which dictionary does STE base its approved meanings and spelling? | Merriam-Webster’s dictionary. STE bases its approved meanings and spelling on American English. | CL-1-STE100-FAQ, `asd-ste100-faq.html` line 205 |
| CQ-CL-22 | L2 | Which association owns the standard that the ASD Simplified Technical English Maintenance Group maintains? | Aerospace, Security and Defence Industries Association of Europe. The STEMG maintains the STE standard (CQ-CL-16), and ASD owns the ASD-STE100 standard (CQ-CL-17). | CL-1-STE100-FAQ, `asd-ste100-faq.html` lines 213, 220, 490 and 496 |
