---
layout: default
---

# Engineering Skills

Engineering Skills gives an AI assistant procedures and tools for engineering work. Ask it to review requirements, trace decisions to their sources, or write a technical report. With project setup, the assistant can also reopen earlier decisions and show which evidence it used.

## TLDR Install

From the project directory, run the installer. Select the assistant application and the skills to install.

```sh
npx skills add leomrocha/engineering-skills
```

Then tell the agent to use those skills.

<a name="installation-and-use"></a>
<a name="general-installation-with-nodejs-and-npx"></a>
<a name="set-up-a-client-project"></a>

[Installation manual](https://github.com/leomrocha/engineering-skills/blob/master/reference/client-setup.md) · [Project setup for memory and knowledge search](https://github.com/leomrocha/engineering-skills/blob/master/reference/client-setup.md#set-up-a-client-project)

## Contents

- [TLDR Install](#tldr-install)
- [Profiles](#profiles)
- [Examples](#examples)
- [Architecture](#architecture)
- [Memory, recall and knowledge search](#memory-recall-and-knowledge-search)
- [Engineering language](#engineering-language)
- [Technical details](#technical-details)
  - [Skills](#skills)
- [Documentation](#documentation)
- [Related projects and sources](#related-projects-and-sources)
- [License](#license)

## Profiles

A profile tells the assistant which role to take. An architect reviewing a floor plan looks at how people will use the space. A software engineer reviewing a change looks at what the code does and which test checks it. Choose a role from the [13-profile catalogue](https://github.com/leomrocha/engineering-skills/blob/master/profiles/README.md).

## Examples

**Clarify a requirement before writing a test.**

> The requirement says “the system must start quickly.” What do we need to agree on before we can test it?

The missing details are the event that starts the clock, what counts as “started,” and the longest acceptable time. The team sets that limit.

**Write a handover from test notes.**

> Use Engineering Writing. Make a handover note from these results: Monday’s power test passed. The network test stopped when the connection dropped. Jo will repeat it on Friday.

A handover could read: “The power test passed on Monday. We still need a network test result. Jo will repeat the test on Friday.”

## Architecture

The assistant follows the selected skill. Local scripts run checks on the project inputs. A project with the runtime configured can also save the result or look up a source.

[![The assistant calls local tools. Scripts check project inputs. The knowledge reader opens enabled sources, and the project keeps its task records and reports.](assets/engineering-skills-overview.png)](https://github.com/leomrocha/engineering-skills/blob/master/docs/architecture/detailed.md)

[Architecture overview](https://leomrocha.github.io/engineering-skills/architecture/overview.html) · [Diagrams of the assistant, tools and project data](https://github.com/leomrocha/engineering-skills/blob/master/docs/architecture/detailed.md)

## Memory, recall and knowledge search

**Resume earlier work.** A task ID leads back to the project's recorded decisions and observations. If a requirement changes, the assistant can trace which checks used the earlier revision. An exact logbook reference opens the original entry.

**Find a source.** Knowledge Search looks in the collections the project owner enables. It returns the procedure with its edition and section, so the reader can check the source.

[![Two paths: a task ID leads to earlier project decisions and observations. A procedure search leads to a source edition and section in an enabled collection.](assets/recall-and-source-search.svg)](https://leomrocha.github.io/engineering-skills/memory-and-knowledge.html)

[Set up a client project](https://github.com/leomrocha/engineering-skills/blob/master/reference/client-setup.md#set-up-a-client-project) · [Reopen a logbook entry, resume a task or find a checklist](https://leomrocha.github.io/engineering-skills/memory-and-knowledge.html)

## Engineering language

The writing and review skills use Simplified Technical English. They check the meaning of technical terms, name the actor and keep quantities, units and operating conditions with each claim. The reference for Simplified Technical English is ASD-STE100, Issue 9. [Controlled-language procedures and examples](https://github.com/leomrocha/engineering-skills/blob/master/docs/controlled-language.md)

The package also contains grammar models for French and German instructions. French examples cover infinitive commands and subject–verb agreement. German examples cover formal address and separable verbs. The language collection includes French, German, Italian and Portuguese writing references. The search study examines Multilingual E5 for finding text across languages. [Language sources and models](https://github.com/leomrocha/engineering-skills/blob/master/BIBLIOGRAPHY.md#controlled-language-and-multilingual-models)

## Technical details

### Skills

1. [Engineering discussion](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-discussion/SKILL.md) investigates a question with the selected profile and identifies evidence for a decision.
2. [Engineering writing](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-writing/SKILL.md) gives the shared format for plans, reports, summaries and technical replies.
3. [Engineering format](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-format/SKILL.md) renders records such as requirements, decisions and verification reports from templates.
4. [Feature tolerances](https://github.com/leomrocha/engineering-skills/blob/master/skills/feature-tolerances/SKILL.md) records undefined and specified tolerances, preserves proposals separately and compares a measured value with the limits in its source.
5. [Knowledge search](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md) finds versioned procedures and checklists, then evaluates project observations against their source records.
6. [Knowledge curation](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-curation/SKILL.md) registers approved publisher material and builds and checks candidate snapshots for local use.
7. [Verified improvement](https://github.com/leomrocha/engineering-skills/blob/master/skills/verified-improvement/SKILL.md) records project-local decisions, failures and tests in a private logbook.
8. [Engineering controlled language](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-controlled-language/SKILL.md) checks technical wording, identifies the passages that need attention and records which sections a release review covered. See the [controlled-language operator guide](https://github.com/leomrocha/engineering-skills/blob/master/docs/controlled-language.md).
9. [Engineering router](https://github.com/leomrocha/engineering-skills/blob/master/skills/engineering-router/SKILL.md) loads before the other package skills and selects them for a request.
10. [Software engineering](https://github.com/leomrocha/engineering-skills/blob/master/skills/software-engineering/SKILL.md) selects software methods from the knowledge base with the software engineer profile and keeps each code fact with its file, line and commit.

## Documentation

- [Documentation index](https://github.com/leomrocha/engineering-skills/blob/master/DOCUMENTATION.md)
- [Benchmarks of Engineering Skills](benchmarks/)
- [Technical reference index](https://github.com/leomrocha/engineering-skills/blob/master/reference/technical.md)
- [Engineering resource catalogue](https://github.com/leomrocha/engineering-skills/blob/master/reference/engineering-resources.md)
- [Installation and client reference](https://github.com/leomrocha/engineering-skills/blob/master/reference/client-setup.md)
- [Project controls and task records](https://github.com/leomrocha/engineering-skills/blob/master/docs/harness.md)
- [Package commands and configuration](https://github.com/leomrocha/engineering-skills/blob/master/contracts/package.md)
- [Dependencies and licensing](https://github.com/leomrocha/engineering-skills/blob/master/reference/client-setup.md#dependencies-and-licensing)

## Related projects and sources

Search the [CAD Models catalogue](https://leomrocha.github.io/cad-models/) for reusable parts, assemblies and drawings. Use the [3D CAD Modeling guides](https://leomrocha.github.io/3d-cad-modeling/) to inspect drawings, build geometry or translate model files.

[Engineering Skills website](https://leomrocha.github.io/engineering-skills/)

[Bibliography and project inspirations](https://github.com/leomrocha/engineering-skills/blob/master/BIBLIOGRAPHY.md) · [Roadmap and direction](https://github.com/leomrocha/engineering-skills/blob/master/ROADMAP.md)

Use [manual validation](https://github.com/leomrocha/engineering-skills/blob/master/MANUAL-VALIDATION.md) for the recorded arithmetic review and software benchmark checks. The [source register](https://github.com/leomrocha/engineering-skills/blob/master/SOURCE-REGISTER.md) identifies source material and attribution.

## License

Use the [MIT + No Capture License (MITNC-1.1)](https://github.com/leomrocha/engineering-skills/blob/master/LICENSE). See the [source register](https://github.com/leomrocha/engineering-skills/blob/master/SOURCE-REGISTER.md) for attribution and original sources.
