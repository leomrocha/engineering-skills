---
layout: default
title: Sources and design references
---

# Sources and design references

[Engineering Skills](https://leomrocha.github.io/engineering-skills/) › [Sources, validation and direction](https://github.com/leomrocha/engineering-skills/blob/master/DOCUMENTATION.md#sources-validation-and-direction)

## Cognitive science and neuroscience

**Working memory.** Alan Baddeley’s *Working Memory* (1992) describes the temporary storage and manipulation of information during cognitive tasks. A useful comparison in Engineering Skills is the task view: the reader can inspect the records relevant to one request while the project retains the originals. [Science paper](https://doi.org/10.1126/science.1736359)

**Memory across time.** William Scoville and Brenda Milner’s *Loss of Recent Memory After Bilateral Hippocampal Lesions* (1957) reports clinical observations of impaired memory after surgery. It provides background on human memory. Engineering Skills uses explicit record identifiers, revisions and stored links for recall. The clinical study evaluated people; the project tests evaluate software behavior. [Original paper](https://doi.org/10.1136/jnnp.20.1.11)

These readings explain the comparison. The project evidence for recall comes from its [task recall tests](https://github.com/leomrocha/engineering-skills/blob/master/tests/test_functional_recall.py), including cases for changed inputs, competing references and project scope.

## Project and engineering references

**Engineering roles.** The profile catalogue cites BMAD as a design reference for role-based profiles. Engineering Skills gives each role a discipline question and selects a procedure for the task. [Profile catalogue](https://github.com/leomrocha/engineering-skills/blob/master/profiles/README.md) · [BMAD documentation](https://docs.bmad-method.org/)

**Verification.** The NASA Systems Engineering Handbook supplies the source for the verification preparation example. The example identifies the checklist revision and the approval record the reviewer needs. [NASA handbook](https://www.nasa.gov/reference/systems-engineering-handbook/) · [Project checklist example](https://leomrocha.github.io/engineering-skills/memory-and-knowledge.html#find-and-apply-a-knowledge-base-checklist)

**Knowledge retrieval.** The project documents its use of SQLite full-text indexing for resource search. Its search research records the components it evaluated and the scope of its checks. [SQLite FTS5 documentation](https://www.sqlite.org/fts5.html) · [Project search research](https://github.com/leomrocha/engineering-skills/blob/master/docs/kb-search-research.md)

See the [source register](https://github.com/leomrocha/engineering-skills/blob/master/SOURCE-REGISTER.md) for attribution and reuse terms.
