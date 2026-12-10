# Improvement loop specification

## Terms

1. **Improvement loop**

   A sequence of iterations. Each iteration improves a knowledge base and the code, skills, scripts, instructions and commands that build the knowledge base.


2. **Iteration**

   One pass of the improvement loop. An iteration processes one input and works toward one target.


3. **Run**

   One execution of the plan of one or more iterations. Agents, scripts and commands do the work of a run.


4. **Step**

   One unit of work inside a run. An agent, a script or a command does the work of a step.


5. **Task**

   The work that one step does. Each task has a difficulty and a size.

## Improvement in place

An iteration starts from the current knowledge base, the current build folder and the current code. No iteration rebuilds a knowledge base from scratch. No iteration deletes a knowledge base to start again.

An iteration adds content and improves the existing records. Where the iteration needs a change, the iteration also improves the code, the skills, the scripts, the instructions and the commands.

## Iteration input

The input of an iteration is the set of material that the iteration processes. The user decides the input before the run starts. No agent, no script and no command chooses the input.

A set of terms, a subset of documents and a subset of pages are examples of an input. These examples do not define the input.

## Iteration target

The target of an iteration is the part of the knowledge base, the code, the skills, the scripts, the instructions or the commands that the iteration improves. The user decides the target.

A `kb_domain` row is one option for a target. A `kb_domain` row records a field of use of a meaning (table `kb_domain` of `kb/ontology.sql`). The user can also choose a target that names no domain.

## Benchmark knowledge base

A benchmark knowledge base is a knowledge base that `kb/benchmark.py` builds from the target files of a benchmark profile (key `targets` of `kb/benchmark.py`) and measures. A measure is a check of `kb/benchmark.py` that gives a value for one property of a built knowledge base.

A run builds and measures the benchmark knowledge base only when the user gives the instruction.

A generalization check builds a knowledge base with the changed code, skills, scripts, instructions and commands. This knowledge base lies outside the target of the iteration. This specification names no command for the generalization check yet. The generalization check shows the effect of a change outside the target. A run starts the generalization check only when the user gives the instruction.

## Git

When git is available, each agent of a run makes at least 1 commit. When git is not available, no agent makes a commit.

## Gaps, unknowns and faults

A gap is a missing part of a record. A known unknown is a missing part that a mark of the knowledge base names. A fault is an error in a record, in the code, in a skill, in a script, in an instruction or in a command.

An iteration closes a gap, a known unknown or a fault only with the sources that the same iteration acquired, loaded and indexed. An iteration closes an item when these sources give the missing part or the correction. The iteration leaves the other items open for a later iteration.

These rules apply to every gap, every unknown and every fault. An iteration can target them by `kb_domain`.

When the target of an iteration is to fix gaps, the iteration receives the research and the sources about these gaps.

An unknown unknown is a missing part that no mark of the knowledge base names. The knowledge base follows the open world assumption: a fact that the knowledge base does not hold is unknown, and the knowledge base does not state it as false. Measures find unknown unknowns.

## Concurrent writes

The plan of a run prevents 2 writes to the same file or to the same database at the same time. The plan gives each file and each database to one step at a time.

SQLite controls the writes to a database file. No run lock file exists.

## Changes to code, skills, scripts, instructions and commands

By default, an iteration proposes each change to the code, the skills, the scripts, the instructions and the commands. A setting of the run lets the iteration apply the change. This specification names no setting and no command option yet.

## Agents and commands

Agents run the scripts and the commands directly. No agent writes a list of commands for another actor to run.

## Task difficulty and task size

Each task carries a difficulty number and a size number. Both numbers come from one scale of the project. The level of a task is its difficulty number and its size number. Each task also carries its actual size when the run knows the size at runtime.

Code sets the levels of single tasks. Prompts carry initial levels from earlier runs. The run configuration maps the levels to models. This specification sets no value of the scale yet.

## Loops

No step runs an unconstrained loop. Each step has a fixed round count. The plan of a run states the round count of each step. No retry repeats the same input.
