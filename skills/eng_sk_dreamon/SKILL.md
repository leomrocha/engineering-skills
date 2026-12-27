---
name: eng-sk-dreamon
description: "Local control only. Downstream usage varies. DreamOn: improve the engine, the project, the memory or the knowledge bases."
---

# eng_sk_dreamon

Give command guidance unless the current host received an authorized DreamOn assignment. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

The local control handler starts no model. Account separately for any downstream search and agent work. Assistance controls permit a method inside an authorized stage. They never schedule work. Read pending questions in review. Treat responses as evidence, never authority.

If the ordinary result contains a saved pending assignment and the current host has an authorized helper capability, record its dispatch reservation using the original assignment and receipt. After a repeat reservation reports reconnect, query the original host using the same assignment ID before any new launch. Keep an unconfirmed outcome pending. Record the observed worker handle at dispatch and at execution. Return only the typed answer and the original receipt. Continue the same finding and stage. Cancel the exact pending worker when that host supports cancellation after a stop. If no host capability is available, retain the assignment and report the missing judgment. See [the host handoff and return contract](../../docs/dreamon-effects.md#review-an-investigation-assignment).

Use `/eng_sk_dreamon` for project stages and reports. Use `area` for earlier workflows and `export stats` to write HTML. Stage and run controls can operate while continuous operation is off. Use --area with run, on or off to distinguish a stage command from an earlier workflow.

Only the operator can confirm a loop in the current interactive project terminal. Agents, hooks, schedulers and saved settings cannot grant repeat authorization.

- `/eng_sk_dreamon prepare 0123456789abcdef0123456789abcdef correction.patch failure=test_issue.Case.test_retry` — Prepare one correction for a manual iteration and name its checks. Terminal: `eng_sk /eng_sk_dreamon prepare 0123456789abcdef0123456789abcdef correction.patch failure=test_issue.Case.test_retry`.
- `/eng_sk_dreamon memory-decision 0123456789abcdef0123456789abcdef reject` — Record an explicit decision on one memory proposal in the original session. Terminal: `eng_sk /eng_sk_dreamon memory-decision 0123456789abcdef0123456789abcdef reject`.
- `/eng_sk_dreamon authorize proposal.json` — Review the exact correction and grant its scope through the local terminal. Terminal: `eng_sk /eng_sk_dreamon authorize proposal.json`.
- `/eng_sk_dreamon` — Run or resume one iteration and return its report. Terminal: `eng_sk /eng_sk_dreamon`.
- `/eng_sk_dreamon run` — Run or resume one iteration and return its report. Terminal: `eng_sk /eng_sk_dreamon run`.
- `/eng_sk_dreamon run --iterations 2` — Run at most the specified number of iterations after interactive user confirmation. Terminal: `eng_sk /eng_sk_dreamon run --iterations 2`.
- `/eng_sk_dreamon run --until-idle` — Run distinct eligible iterations until idle or another stop condition after interactive user confirmation. Terminal: `eng_sk /eng_sk_dreamon run --until-idle`.
- `/eng_sk_dreamon run --area engine` — Run or resume one iteration for an area or one exact finding. Terminal: `eng_sk /eng_sk_dreamon run --area engine`.
- `/eng_sk_dreamon run --finding 0123456789abcdef0123456789abcdef` — Run or resume one iteration for an area or one exact finding. Terminal: `eng_sk /eng_sk_dreamon run --finding 0123456789abcdef0123456789abcdef`.
- `/eng_sk_dreamon on` — Enable continuous operation without starting an iteration. Terminal: `eng_sk /eng_sk_dreamon on`.
- `/eng_sk_dreamon on analyse engine` — Enable continuous operation for an area or enable a stage for the project or area. Terminal: `eng_sk /eng_sk_dreamon on analyse engine`.
- `/eng_sk_dreamon on --area memory` — Enable continuous operation for an area or enable a stage for the project or area. Terminal: `eng_sk /eng_sk_dreamon on --area memory`.
- `/eng_sk_dreamon on agents` — Set agent assistance to on. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon on agents`.
- `/eng_sk_dreamon on assist-investigate` — Set agent assistance to on. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon on assist-investigate`.
- `/eng_sk_dreamon on assist-propose` — Set agent assistance to on. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon on assist-propose`.
- `/eng_sk_dreamon on assist-fix` — Set agent assistance to on. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon on assist-fix`.
- `/eng_sk_dreamon on ask-assist-fix` — Set agent assistance to ask. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon on ask-assist-fix`.
- `/eng_sk_dreamon off` — Stop automatic triggers and preserve recoverable progress. Terminal: `eng_sk /eng_sk_dreamon off`.
- `/eng_sk_dreamon off propose engine` — Stop automatic operation for an area or disable a stage for the project or area. Terminal: `eng_sk /eng_sk_dreamon off propose engine`.
- `/eng_sk_dreamon off --area memory` — Stop automatic operation for an area or disable a stage for the project or area. Terminal: `eng_sk /eng_sk_dreamon off --area memory`.
- `/eng_sk_dreamon off agents` — Set agent assistance to off. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon off agents`.
- `/eng_sk_dreamon off assist-investigate` — Set agent assistance to off. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon off assist-investigate`.
- `/eng_sk_dreamon off assist-propose` — Set agent assistance to off. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon off assist-propose`.
- `/eng_sk_dreamon off assist-fix` — Set agent assistance to off. Keep stage scheduling and write authority unchanged. Terminal: `eng_sk /eng_sk_dreamon off assist-fix`.
- `/eng_sk_dreamon capture engine` — Capture available activity and pending events once. Terminal: `eng_sk /eng_sk_dreamon capture engine`.
- `/eng_sk_dreamon consolidate engine` — Consolidate existing records once. Terminal: `eng_sk /eng_sk_dreamon consolidate engine`.
- `/eng_sk_dreamon analyse engine` — Analyse existing consolidated evidence once. Terminal: `eng_sk /eng_sk_dreamon analyse engine`.
- `/eng_sk_dreamon propose engine` — Investigate findings and prepare proposals once. Terminal: `eng_sk /eng_sk_dreamon propose engine`.
- `/eng_sk_dreamon implement engine` — Apply eligible proposals and verify their effects once. Terminal: `eng_sk /eng_sk_dreamon implement engine`.
- `/eng_sk_dreamon fix engine` — Use the same implementation path and checks as implement. Terminal: `eng_sk /eng_sk_dreamon fix engine`.
- `/eng_sk_dreamon status engine` — Show saved and effective settings, sources, stage, remaining resources, reader positions, unresolved work and stop reasons. Terminal: `eng_sk /eng_sk_dreamon status engine`.
- `/eng_sk_dreamon review engine` — Inspect private observations, remedies, missing evidence and decisions. Use --assignment ID to read one current task and its return fields. Terminal: `eng_sk /eng_sk_dreamon review engine`.
- `/eng_sk_dreamon stats engine` — Read measurements, coverage, expenditure and changes without exporting a file. Terminal: `eng_sk /eng_sk_dreamon stats engine`.
- `/eng_sk_dreamon report` — Render cumulative evidence in Markdown and JSON. Terminal: `eng_sk /eng_sk_dreamon report`.
- `/eng_sk_dreamon report engine` — Render existing evidence for an area, named stage or recorded iteration ID in Markdown and JSON. Terminal: `eng_sk /eng_sk_dreamon report engine`.
- `/eng_sk_dreamon report analyse engine` — Render existing evidence for an area, named stage or recorded iteration ID in Markdown and JSON. Terminal: `eng_sk /eng_sk_dreamon report analyse engine`.
- `/eng_sk_dreamon report 0123456789abcdef0123456789abcdef` — Render existing evidence for an area, named stage or recorded iteration ID in Markdown and JSON. Terminal: `eng_sk /eng_sk_dreamon report 0123456789abcdef0123456789abcdef`.
- `/eng_sk_dreamon area status` — Show for each area: on or off, the last iteration, the issues with the highest count and the change of the last iteration. Show the waiting entries of each reader of the project log. The command writes nothing. Terminal: `eng_sk /eng_sk_dreamon area status`.
- `/eng_sk_dreamon area on engine` — Turn the improvement of one area on: engine, project, memory or knowledge. The command starts no iteration. Each area is off until this command. Terminal: `eng_sk /eng_sk_dreamon area on engine`.
- `/eng_sk_dreamon area off engine` — Turn the improvement of one area and its automatic mode off. Each file stays, and a running iteration goes on to its end. Terminal: `eng_sk /eng_sk_dreamon area off engine`.
- `/eng_sk_dreamon area run engine` — Start one iteration of an area that is on, or continue its unfinished iteration. The command starts no agent. The reply gives the next command. Terminal: `eng_sk /eng_sk_dreamon area run engine`.
- `/eng_sk_dreamon area auto on engine` — Let the prompt hook and the session hook collect the events and compact the project log. Both steps are programs and send no model request. The command needs an area that is on and the event capture. Terminal: `eng_sk /eng_sk_dreamon area auto on engine`.
- `/eng_sk_dreamon area auto off engine` — End the automatic mode of one area. The area stays on. Terminal: `eng_sk /eng_sk_dreamon area auto off engine`.
- `/eng_sk_dreamon area review` — Show each proposal with its evidence, its test, its expected gain and one case against it. The field missing names each absent part. The command writes nothing. Terminal: `eng_sk /eng_sk_dreamon area review`.
- `/eng_sk_dreamon export stats` — Export legacy iteration statistics to one local HTML page. Terminal: `eng_sk /eng_sk_dreamon export stats`.
- `/eng_sk_dreamon area share patch` — Show the fields of the record. With the record, write a patch file from a reviewed COMMON change after a privacy test. Terminal: `eng_sk /eng_sk_dreamon area share patch`.
- `/eng_sk_dreamon area share pr` — Show the fields of the record. With the record, show the exact text and diff, and open or prepare the pull request after the approval of the user. The command pushes nothing. Terminal: `eng_sk /eng_sk_dreamon area share pr`.
