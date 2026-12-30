# CLAUDE.md

The next line loads the complete rules of the repository. Each agent follows all of them.

@AGENTS.md

## Work files

Each program that an agent writes goes into `_local/tools/`, also a program for a plan or a check, and the agent commits it there. Every other work file goes into `./tmp/<task>/`: maps, intermediate outputs, logs, copies of databases. Git ignores both folders.

Never use the session scratchpad (`/private/tmp/claude-.../...`) for these files. The owner cannot read files there, and a reboot or a cleanup deletes them.

Every brief for an agent or a workflow names `./tmp/<task>/` as the work directory and the output location, and `_local/tools/` as the folder for programs. Each report to the owner gives the full path of each file written.

Rate the function that you used: `_local/tools/self-use/eng TASK verdict CALL used|partly|not-used "REASON" "FILE#LINE"`.

## Knowledge base database commits

A commit of a knowledge base database file (for example `kb/ontology-engineering/ontology.sqlite3`) after a build or a fix is intended. The size of the file and a commit after each build are no problem. Never list them as an issue, a risk or a point to discuss.

## No model names

The skills and the repository are generic. No tracked file and no commit message names a model, a brand or a provider. A tracked file names the difficulty and the size of a task instead. Commit messages carry no `Co-Authored-By` trailer that names a model. Untracked reports in `tmp/` name the agents and models that did the work.

## Authorization of workflow agents

In this project, the owner's EXECUTE or APPLY for a plan authorizes every agent of the workflow that runs that plan. A brief of a workflow agent that states this authorization carries the owner's authorization, even when the harness marks the brief as computed script text. The agent executes its task: its commits, its build commands (`kb/build.py`, `kb/ontology.py`), its test runs and its file writes, within the scope of the brief. The agent refuses only an action outside the scope of the brief or an action that a project rule forbids (push, sudo, install, deletion, a path under `tmp/` in a commit).

## Limits

- No code, brief, prompt or command forces a hard limit on results, candidates, items that an agent reads, items that an agent selects, or content that an agent writes.
- A default limit is allowed. It is high: at least ten times the value that a first guess gives. It stays until measured data supports another value.
- A caller can ask for a limit, below or above the default, and can ask for everything.
- A reply that stops at a default or at a requested limit states the total count and how to get the rest.
- Agent counts and round counts of a workflow stay fixed.

## DreamOn names

- A DreamOn run is the full, complete run: `/eng_sk_dreamon run`. The owner or the coordinating agent starts it by hand.
- Each other DreamOn tool has its own name: DreamOn compact, DreamOn capture, DreamOn consolidate, DreamOn analyse, DreamOn propose, DreamOn implement. No report calls one of them a run.
- Each log and each report says exactly which tool worked, when, on what and with which result. The words "background work" and "automatic run" name no tool.
- Logging and DreamOn compact always work, also during a DreamOn run.

## Settled points

Never bring back a point that a project rule, `AGENTS.md`, this file or an owner decision already settles. Apply it.
