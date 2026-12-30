# User interaction and management: discussion

This document collects ideas. It defines nothing and authorizes no work. A later document, `ux-direction.md`, will hold the defined points.

Each part separates four kinds of text:

- **Owner**: what the owner said.
- **Proposition**: what the agent suggests. The owner has not accepted it.
- **Present state**: what the agent read or tested in the repository or on the computer of the owner.
- **Open**: a question without an answer.

Each example, name, order, table and list in this document is an example. No list is complete.


## 1. Subject of this document

**Owner**

- The architecture is the core function: it does the actual work.
- Management, views, navigation and communication are another dimension of the work. They are also important.
- This document covers that second dimension.
- The goal is a complete harness, with its own way to work, to build and to show. The hooks of the present clients limit the project.
- The harness works like a company: talk with the customer, design, research, implementation, making tools, using tools and improving tools.
- The feeling of the usage is one thing. The feature behind it is another thing.

**Present state**

- [The project direction](../engineering-skills-direction.md) describes the core architecture.

**Proposition**

- The feature stays small and stable. The window can then change many times without a change of the feature.
- The discussion spends its time on the feeling, because only the owner can say what is right there.


## 2. Good enough to start

**Owner**

- The first version does not need to be perfect. It must work well enough to build itself.
- Almost nothing needs an invention. Most parts exist in one form or another. The work is to put them together.
- Each part has its simplest form. The level of a template, a demo or a tutorial is enough for many features.
- The base of the factory is already in work: agents work, the log holds what happens, and DreamOn finds what to improve.
- The reading of each message comes first, together with the chief engineer. The other parts follow.
- When a role does not exist, the project creates it.
- The project always starts simple.

**Proposition**

- First version:
  - a list of agents with their state and last message
  - one open chat, where the owner can talk to the agent and stop it
  - the task list of one team
  - each agent starts with its profile and its goal
  - a result stays saved after a restart
- Test of the first version: the harness makes one real improvement to itself, with a tested commit, and the owner follows it on the screen.
- Graphs, pixel art, the dictionary and the activity vector follow. The harness helps to build them.
- The list of files in use and one shared test service save time early, also without a window.

**Open**

- Does the first version have a window, or is a terminal enough? Chats, boards and task lists beside each other fit a window better.


## 3. Find another way

**Owner**

- Agents stop because they are too strict. They do not look for solutions, and they move away from the goal.
- The first change is more FIND ANOTHER WAY rules and fewer STOP rules. This has priority in the fixes.
- A small improvement is better than no improvement. Each iteration improves something.
- The harness finds work, improves itself and builds its own tools and scripts.

**Proposition**

- Each task carries its goal, the smallest useful result and a measure.
- A blocked agent tries another way, then a smaller result, then other useful work. It records the blocker.
- For each STOP rule, the project names the damage that the rule prevents. A next step replaces a rule that prevents no damage.
- A reviewer gives a correction with each defect.

**Open**

- Which STOP rules stay?


## 4. Direct contact with the worker

**Owner**

- The agent that does the work talks to the owner directly. Examples: a merge, a pull, a search.
- The work does not pass through the chief first.
- When the owner starts to write about a merge, the merge agent comes. It uses its existing chat, or a new chat opens, or its chat comes to the front.
- The owner can talk to each agent.
- A worker that needs the owner sends a message. The messages work as in a chat application.
- The owner can answer a subagent directly, or approve with a click.

**Proposition**

- Code recognises the subject and shows the worker beside the text of the owner. The window does not change while the owner types.
- The worker has the state ready before it talks. Example for a merge: new commits, open files and possible conflicts.
- The arrival of a worker gives no permission to act.
- A message with several subjects goes to several workers. The owner sees which part went to which worker.
- Code keeps a shared list of the files that each worker uses, so that two workers do not change one file at the same time.
- While a worker waits for an answer, it continues with the work that does not depend on the answer.

**Open**

- What happens when no worker fits the subject?
- When does a chat end, and how does the owner find it again?


## 5. Chief engineer

**Owner**

- One main chief engineer coordinates, is always available and has direct access to everything.
- The chief is a real engineer: it thinks, searches and checks before it acts. It does not simply agree with the owner.
- Code does the checks and searches automatically. The chief gets a summary and pointers to the details.
- The chief can see everything. Its context stays limited: the chief can read a detail, but does not need to.

**Proposition**

- The chief receives short lines: who started, who finished, what is blocked and what the owner decided.
- The chief opens the details when the owner asks, or when the work of two agents collides.
- Before each answer, code prepares a brief: running work, related decisions, code facts, test results and pointers.
- The chief shows the evidence for and against an idea.
- The chief gives long work to other agents and stays free for the owner.
- The chief stays one role. A second role, a coordinator, only passes messages on. A list of tasks replaces it (part 21).

**Open**

- Which events reach the chief at once, and which ones wait until the chief asks?

**Present state**

- On 2026-12-29 one agent discussed with the owner and also started agents, followed them, ran tests and repaired an installation. The management filled the chat and the context of this agent.


## 6. Teams, roles and limits

**Owner**

- The project needs more roles and profiles than clerks. Each one is defined and ready to work.
- Dedicated teams work on different subjects. The owner can call more or fewer engineers to a team at any time.
- Teams and sections have their own chats, boards and task places.
- Configuration sets limits for the numbers of agents. Each limit has a default.
- The existing profiles are not used, and use was the intention. To have a thing is not the same as to use it.
- Limits are a must. They cover several things.
- One maximum covers the complete swarm. Another maximum covers each team.
- The limit comes first. Then a team calls more engineers if the user allows it.
- The user sees the limits somewhere.
- Each team has the setting `no`, `ask` or `yes`:
  - `no`: the team keeps its engineers.
  - `ask`: the team asks the user each time.
  - `yes`: the team calls engineers by itself, up to its limit.
- The list of limited things and the form of their display are possible options. They are not clear yet.

**Present state**

- [The profile catalogue](../profiles/README.md) has 13 profiles. Most of them are engineering disciplines.

**Proposition**

- Possible further roles: customer engineer, designer, toolmaker, production lead, delivery engineer and improvement engineer.
- The program that starts an agent attaches the profile, the tools and the measure.
- Each new role starts on real work.
- A section groups several teams.
- Limits exist for the complete harness, a section, a team and a workflow. At a limit, new work waits in a visible queue.
- A second limit covers consumption. A few agents with a large model can use more than many agents with a small one.
- Example of limited things, with invented numbers:

  | What the limit counts | Complete swarm | One team |
  |---|---|---|
  | Engineers that work at the same time | 8 | 3 |
  | Tokens in one hour | 2,000,000 | 500,000 |
  | Tests that run at the same time | 3 | no own limit |

- The maximum of the swarm always wins. A helper of an engineer counts as an engineer.
- A lower limit stops nobody. Engineers finish their task, and no new task starts until the number fits.
- Code asks for more engineers only when tasks wait for people. More engineers do not help when tasks wait for files or for other tasks.
- One place stays free for a direct order of the owner.

**Open**

- Which teams come first?
- Which setting does a new team have at its start?


## 7. Orders and their meaning

**Owner**

- The system must not misread the words of the owner.
- The owner can pause everything as it is, and can stop one thing or a group of things, with an order or a button.
- `STOP` goes to the agent that the owner talks to, the chief included. That agent stops and waits. The other agents continue.
- `STOP TEAM name` stops that team. `STOP WORKFLOW name` stops that workflow. The same holds when the owner writes the order to the chief.
- `STOP ALL APPLY` stops everything.
- The harness catches these orders and executes them itself. It does not ask an agent to do it.
- These orders are examples. The complete set does not exist yet.
- The words `APPLY` and `EXECUTE` give an order.
- A message without an order starts nothing, stops nothing and pauses nothing.
- A discussion about orders gives no order.
- A wrong action has cost several hours, millions of tokens and lost work. A missed order costs one message.

**Present state**

- The stop pattern in `harness/operations.py` reads `STOP ALL APPLY` as an order to stop a thing with the name `ALL APPLY`.
- The same pattern finds no stop order in a quoted example.

**Proposition**

- Exact rules read orders. A classifier never gives permission.
- The harness shows at once what it stopped and what continues.
- An unknown name stops nothing. The harness shows the nearest names.
- `STOP TEAM` stops only the agents of that team. A workflow that uses them shows that it waits.
- A message that the owner marks as discussion executes no order.
- `STOP` works when the database is down, because the harness acts on the process.
- The number of false orders is zero, for a start and for a stop. The project reduces missed orders one form at a time.
- When two readings are possible, the result is `NO ORDER`.
- Work that the owner ordered earlier goes on. The reading names this work.

**Open**

- Which orders does the owner need?
- Does a stopped agent stop in the middle of a step, for example while it writes a file, or does it finish the step first?
- What does a paused agent keep, and how does it continue?


## 8. Reading of each message

**Owner**

- The spaCy classifier processes the message before the agent reads it.
- The result is a set of metadata about the message and its context. Examples: `STATUS`, `ORDER`, `THIS IS A QUESTION, ANSWER FIRST`.
- A panel shows the interpretation of the harness. The owner can open, close, collapse and expand it.
- The first hook analyses each message fast, before the agent reads it. It prepares the agent and does not constrain it too much.
- The result has a form like JSON or GBNF. It says:
  - if the message gives execution rights
  - which questions the message contains, and that the agent must answer them
  - if there is something to think about
  - the spectrum of the dimensions, for example discussion and planning
- When the message has no execution order, the result says clearly that the agent must run nothing, stop nothing and pause nothing.
- The reading must not find an order in a discussion about orders.
- A test bed with real examples comes before the implementation. More examples follow over time.

**Present state**

- The word rules run first. The classifier fills only what the rules leave empty. It separates questions about a cause, a design or a value.
- In [the stored comparison](request-classification.md), the rules gave 59 right answers of 106. The rules with the classifier also gave 59.
- After the merge of `origin/master`, the rules read "Create a report about the physical model" as an order to edit the model. This is a real example of a wrong reading.
- The rules of `harness/requests.py` need a few milliseconds for one message.
- The first set has 72 real messages with a reading. An agent wrote the readings, and the owner has not checked them.
- With 70 of these messages, the present rules found 13 of 24 orders and gave 3 false orders in 46 messages without an order. The rule "the message contains `APPLY` or `EXECUTE`" found 23 of 24 orders and gave 6 false orders.

**Proposition**

- The system reads each part of a message separately. One message can hold a discussion and one order.
- The closed panel shows only the chat. The collapsed panel shows one line, for example `discussion | no order | 3 subjects`. The open panel shows the complete reading.
- The open panel shows:
  - each part with the exact words and its reading
  - each order with its target and its effect, or the reason why the harness did not execute it
  - the agent or team that received each part
  - the activity vector
  - the source of each reading: an exact rule or an estimate of the classifier
- The owner corrects a wrong reading in the panel. When a correction makes an order, the panel shows the effect and asks for a confirmation.
- With the permission of the owner, a correction becomes a training example.
- For an uncertain order, one line appears in the chat, also with a closed panel.
- The panel also shows how the harness read the messages of the agents.
- Example of a result:

  ```
  questions: 1   MUST ANSWER FIRST: "what do you think?"
  execution: NO ORDER in this message.
             START NOTHING NEW. STOP NOTHING. PAUSE NOTHING.
             Work that you already ordered goes on.
  still valid: order for waves 5 to 9
  activity: discussion 3, planning 1, implementation 0
  ```

- The complete text of the owner always reaches the agent. Each order shows the exact words and the target.


## 9. Activity vector

**Owner**

- The owner wants to see the vector of the dimensions of the present work. Examples: discussion, planning, working.
- This is the activity vector of [the stage context](stage-context.md). It needs an implementation.
- The reading of each message contains this vector.

**Present state**

- `docs/stage-context.md` names a displayed activity vector that orders optional help. The agent found no code that calculates the dimensions above.
- [The terminology](terminology.md) defines 18 activities, among them planning, audit, review and implementation. It does not define discussion.
- `harness/goal_events.py` accepts a strength from 0 to 3 for each activity.

**Proposition**

- Each chat shows its own vector, with one value for each activity.
- The owner can correct the vector.
- The vector gives no permission.

**Open**

- Which dimensions does the vector have?
- Does it describe one message, one chat or the complete project?


## 10. Language between agents

**Owner**

- Agents need a common language for messages and reports. Companies also have their own languages.
- JSON is too long. The language is shorter, and code can convert it into JSON or another format.
- The language is readable. Fields have an ID. Pre-defined meanings and dictionaries make the messages shorter.
- It is general and extendable. Definitions exist once, and messages do not repeat them.
- Protobuf was only a comparison. It is not the solution, because it needs a compilation.
- GBNF is the idea for the grammar.
- The language can be a submodule of its own.

**Present state**

- `kb/grammar.py` reads GBNF grammars. The grammars in `kb/controlled-language/` describe controlled sentences, quantities and checks. The agent found none for messages between agents.

**Proposition**

- The dictionary is a plain text file that the harness reads at its start:

  ```
  blocked  = the agent cannot continue in this way
  in-use   = another agent has this file open
  try-copy = the agent continues on a copy
  ```

- An agent writes `blocked t42 in-use kb/ontology.py try-copy`. Code writes the readable sentence for the owner, without a model.
- An ID such as `t42` names a thing that the harness knows. IDs of meanings are short words, not numbers.
- One common dictionary serves all agents. Each team can have a small one of its own. An agent receives only the words that it needs.
- Code makes the GBNF from the dictionary. The grammar checks the form and can guide a local model.
- An unknown word, or a message with a wrong form, still arrives as free text.
- DreamOn can propose a new word for a sentence that agents write often.
- A measurement on real messages compares the length with JSON. It includes the dictionary that an agent must read.

**Open**

- Which meanings come first?


## 11. Chats and boards

**Owner**

- The chats have the basic features of a common team chat.
- A board holds only important announcements. Example: a new version is installed and the agents need a reload.
- The chats need only a few tables and some triggers.

**Proposition**

- Features: channels, direct messages, threads, mentions, the state of each agent, unread messages, search, files, mute and pinned messages.
- The goal, the tasks and the results stand in the task list. Decisions stand in a list that the owner can search, with a link to the chat.
- An announcement says what changed, who it concerns and what to do. The harness delivers it to each agent concerned before the next step of that agent.
- The owner sees who received an announcement and who has done it.
- An announcement leaves the board when everyone has done it, or when a newer one replaces it. The history keeps it.
- Code writes announcements about facts that it knows, such as an installation. The owner and the chief can write too. A worker can propose one.
- Agents do not read a complete group chat. They receive their task, the announcements and the messages for them.
- Code changes the state of a task from real events.


## 12. Views

**Owner**

- The owner sees everything that happens: which agent does it, its points, its states and its messages.
- Possible views:
  - agents as ASCII art or pixel art
  - graph of the agents and their tasks
  - knowledge graph, with the part that an agent looks at
  - skills, scripts and tools in use
- A more comprehensive window application is probably better.
- Interruptions are not acceptable. The default is no interruption.
- A user who asks for something gets it.
- A badge with a number is enough, with one blink when something is ready.
- The status colour of an agent can change, for example from working to ready or to waiting for a check.
- The display is simple, clear, visible and non-intrusive. Nothing runs, shines or blinks repeatedly.
- Other people can prefer something different.
- A plan does not open in front of the owner. It shows that it is ready, and the owner decides when to check it.

**Present state**

- [The interface plan](engineering-ui-plan.md) describes a live view of knowledge calls. The part that the agent read describes no view of agents and their messages.
- [The event store](wave-events.md) records operations, but no message text.

**Proposition**

- All views read one common record of events.
- The application controls the chats itself. It can then open a chat, bring it to the front, pause it or stop it.
- The badge counts only what waits for the owner.
- A word stands beside each colour.
- Several things that become ready together give one blink.
- A plan that waits for a long time shows which of its files changed since then.

**Open**

- Which view does the owner see first?
- A browser page, a desktop application, or both?
- How long do messages stay?


## 13. Parts from outside

**Owner**

- The harness does not start a collection of outside servers and does not install complete applications.
- The project takes only what it needs. It writes the part or extracts it from existing code.
- The parts are components of Engineering Skills that plug in and play.
- Languages: Python, Rust or Go. JavaScript only where Pi or the window needs it.
- Proven base programs stay as they are. Examples: language servers, PostgreSQL, FastAPI and nginx. The project does not rewrite them.

**Proposition**

- Each component does one thing, has a described input and output and has its own test. When one is off or broken, the others continue.
- Python is the first choice, because the present core is Python. Rust or Go follow only where a measurement shows a need.
- The license decides about extracted code. The project records the source and the license of each part.
- Extracted code becomes code that the project maintains. The parts therefore stay small.


## 14. Base program for the harness

**Owner**

- The harness does not start from zero. It uses Pi, because the project already has parts for it.
- `crush` and the DeepSeek harness are other examples. `crush` has LSP support and more controls.
- A program that works well enough is enough.

**Present state**

- The agent read local documentation and help only. It ran no task in either program.
- Pi 0.75.5, license MIT:
  - Another program can start a chat, send a message to a working agent, stop it and read its events.
  - Extensions change the screen, the tools and the messages.
  - An example extension runs subagents.
  - Subagents, permission questions and a planning mode are not built in. Its documentation does not mention LSP.
- `crush` 0.73.0, license FSL-1.1-MIT, which limits the purposes of use:
  - LSP, MCP, hooks, skills, tool permissions, saved chats and a server are present.
  - The agent found no setting for own screens or for the control of several agents.
- The DeepSeek harness is not installed. The exact project is unknown.
- The Pi extension of the project connects to the prompt, the context, the tool results and the end of an agent. [The Pi section](harness.md#run-a-task-through-pi) describes it.

**Proposition**

- Pi is the base, and LSP comes as an addition.
- Roles, language, event record and views stay separate from Pi, so that other clients can use them.


## 15. Language servers

**Owner**

- Language servers are desirable and not optional. The project does not rewrite them.
- They are pluggable. No code names one of them as a fixed part.
- A language server can also serve the internal languages of the project, for example the GBNF language.

**Proposition**

- One line in a settings file names the server of each language, for example `python = pyright-langserver --stdio`.
- The harness starts one server for each language and project folder. The agents of that folder share it.
- After each edit, the harness asks for new errors and gives them to the agent.
- The chief sees the number of open errors, with a pointer to the list.
- When a server fails, the work continues with text search, and the harness shows the missing check.
- A small server for the dictionary shows the meaning of a word, marks an unknown word and suggests words.
- Separate copies of a project need separate servers. The configurable limits cover their memory.


## 16. Database and queues

**Owner**

- Many functions belong directly in the database: a table and a set of SQL scripts. This holds for boards, chats, messages and tasks.
- Queues for databases exist already, also as plugins for PostgreSQL. ZeroMQ is another option. The owner prefers the database.
- Many simple, clean and finished options exist. The harness avoids additional servers.
- PostgreSQL is for team work. For this advance, the owner perhaps stays with PostgreSQL, because the migration work already runs.
- Operational data never mixes with the knowledge graphs, the knowledge bases or other data. In SQLite they are different files. In PostgreSQL they can be different databases on the same server.
- DreamOn data, bugs and to-dos are operational for now. A later split stays possible.

**Present state**

- The plan of the PostgreSQL work contains a later step for team workspaces, with tables for workspaces, members, events, tasks, decisions and messages. No code exists for them.
- That plan gives the work state its own database. It also names a separate database for the project graph. The owner has not confirmed that third database.
- The known PostgreSQL servers on the computer are test containers.

**Proposition**

- Example of the smallest set of tables:

  ```sql
  chat    (id, name, kind)
  member  (chat_id, agent_id, last_read)
  message (id, chat_id, sender, reply_to, kind, text, created_at)
  task    (id, chat_id, title, state, agent_id, created_at)
  ```

- The tables of the PostgreSQL plan and the tables of this document become one design.
- A queue holds work that one agent takes and finishes. Normal tables hold what the owner reads later.
- Candidates from the memory of the agent, not verified: `pgmq` for queues and `pg_cron` for times. Their license, their maintenance and their installation need a check.
- PostgreSQL has `LISTEN` and `NOTIFY` for signals and `SKIP LOCKED` for queues without a plugin.
- What must not get lost goes into the database. ZeroMQ fits live signals only, because it stores nothing on disk. The first version does not need it.
- The harness calls a few functions, for example send, take, finish and give back. The program behind them is a setting.
- A record in one database names a record in another one by its ID. One transaction cannot cover both, so each program can repeat its message safely.
- The harness needs one PostgreSQL server that stays, with a backup for each database.
- When the server is down, agents finish their step, keep their results in files and send them later.

**Open**

- Does "team work" mean several people, or also a team of agents on one computer?
- Does SQLite follow later for a person who works alone?


## 17. Levels from a log entry to a correction

**Owner**

- Logs, grouped logs and real findings need a better separation.
- A finding is an analysed group with more details.
- DreamOn already has a hierarchy in its workflow. The harness uses the same one.
- DreamOn automates what the owner did by hand before: to see what must improve and to give the direction.

**Present state**

- DreamOn has the steps `capture`, `consolidate`, `analyse`, `propose` and `implement`.
- Its code and documents use the word "finding" also for an entry without an analysis, and "bug" for a group with one cause.
- After iteration 2 of the DreamOn work, 1,424 entries were open. Of 1,409 examined entries, none had complete information.

**Proposition**

- Levels, with the step that makes each one:
  1. Log: one entry for each event. Step: `capture`. DreamOn compact makes the storage smaller and does not change the level.
  2. Grouped log: entries that show the same problem, with their number. Step: `consolidate`.
  3. Finding: an analysed group with cause, evidence, effect and importance. Step: `analyse`.
  4. Proposal: a solution for a finding, with its test. Step: `propose`.
  5. Correction: the tested change with its commit. Step: `implement`.
- Each level points to the level below it.
- The work list shows findings, proposals and corrections. The owner can open the groups and logs behind them.
- `analyse` closes a group that is noise or already corrected, with a reason.
- Each level has its own table.
- Code, reports and the window use the same words.
- DreamOn also learns from repeated management work, not only from bugs.
- DreamOn sees when many bugs come from one way of working that must change.

**Open**

- Does the word "bug" stay, and for which level?
- At which level does a bug start that the owner reports?


## 18. Working principle

**Owner**

- The project advances, improves and automates one thing at a time. This is a founding principle for all parts.
- Agents first do the simple things, as they do now. Then the project automates these things one at a time.
- Nothing is forced. Nobody can automate a case that nobody knows yet.
- Classifiers can capture some things and route them. Many other things need an agent that checks.

**Present state**

- [The repository instructions](../AGENTS.md) hold the short principle.
- [The project direction](../engineering-skills-direction.md) and [the router skill](../skills/engineering-router/SKILL.md) hold the cycle and the rules for agents.


## 19. Path of one task

**Proposition**

- One task has these steps:
  1. Talk: the owner and the chief define the goal.
  2. Design: an engineer audits and writes the plan.
  3. Review: the plan shows that it is ready. The owner checks it when the owner wants.
  4. Build: an engineer makes the change.
  5. Check: another engineer tests it and corrects defects.
  6. Install: the new version comes into use.
  7. Measure: a comparison shows time, tokens and failures before and after.
- Each step writes its problems into the log. New tasks come from the log.
- Agents do the management of these steps first. Automation follows one step at a time.

**Open**

- Does this path match the factory that the owner has in mind?


## 20. Tasks and their queue

**Owner**

- A task queue has tags, flags and missions, so that only available and fitting agents get a task.
- A workflow is a more complex task queue.
- Agents, or a router in code, select the best matches.
- Messages go to the next step.
- A task has a state and a lock. Code checks that the task has a good form and a good definition. A reviewer agent can also check it.
- Something much simpler comes first.

**Present state**

- The project stores tasks in several places: the jobs of the harness, the board of the workspace and the work of DreamOn.
- The board has tasks and rights. The agent found no function there that takes and locks a task.
- The project direction already says: "Select the work before selecting the agent."

**Proposition**

- The field `after` connects the tasks of one workflow.
- A tag selects the profile and the knowledge that a new worker loads. It does not select a worker, because the workers differ only in their instructions.
- One worker does one task and then ends, so its context stays small.
- A question or a plan for the owner is a task with the tag `owner`. The badge counts these tasks.
- Before a new table, the project compares the present places and extends one of them.

**Places where a queue can break**

| Break | What helps |
|---|---|
| The text of the task is wrong, and an agent executes it exactly | The exact words of the owner, with a link to the discussion |
| The worker says "done", and the result has a defect | Another agent checks before the state changes to done |
| The owner changes an idea while tasks wait | A state `replaced`, so that no worker takes the old task |
| The list of files is only a guess at the start | The worker adds files during the work |
| A finding concerns another running task | The message also reaches the tasks with the same files |
| The queue only grows | Only ordered tasks enter. The other ones stay in a list of ideas |
| A worker stops in the middle | The lock ends after a time without a sign of the worker |

**Other methods, from the memory of the agent, not verified**

- BMAD: a story file holds the complete context of one task. Its weakness is the number of documents for a small change.
- Kanban: workers pull tasks, and each step has a maximum number of tasks. This is close to the limits of part 6.
- Task Master and Beads: task lists for coding agents, with dependencies and a command for the next ready task.
- Database queues: a lock ends by itself when a worker is silent.

**Open**

- Does an agent read the present documentation of these methods on the web, and with which VPN setting?


## 21. First step: a list in one text file

**Proposition**

- One text file holds one line for each task: state, number, name, files and the task before it. It needs no code.

  ```
  RUNNING  7  Failing tests, check    files: tests/
  WAITING  8  Command hook            after 7
  OWNER   10  Check the plan for the reading of the message
  LIMIT    3 running
  ```

- The chief writes the list and starts one agent for each task. The list needs no lock, because only the chief starts agents.
- Each agent reads the list before it changes a file.
- The owner opens the list at any time. Each task links to its plan.
- The list can break when two agents write at the same moment, or when the chief forgets a line. What happens often shows what to automate first.

**Open**

- Does the owner want this list as the first step?
