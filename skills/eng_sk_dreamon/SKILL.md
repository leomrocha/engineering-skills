---
name: eng_sk_dreamon
description: "Terminal: 0 model requests. DreamOn: improve the engine, the project, the memory or the knowledge bases."
---

# eng_sk_dreamon

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

Use `/dreamon` for project stages and reports. The `/eng_sk_dreamon` forms retain their earlier area behavior. Stage and run controls can operate while continuous operation is off. Pass a specific area when the work concerns only engine, project, memory or knowledge.

Only the operator can confirm a loop in the current interactive project terminal. Agents, hooks, schedulers and saved settings cannot grant repeat authorization.

- `/dreamon` — Run or resume one iteration and return its report. Terminal: `eng_sk /dreamon`.
- `/dreamon run` — Run or resume one iteration and return its report. Terminal: `eng_sk /dreamon run`.
- `/dreamon run --iterations 2` — Run at most the specified number of iterations after interactive user confirmation. Terminal: `eng_sk /dreamon run --iterations 2`.
- `/dreamon run --until-idle` — Run distinct eligible iterations until idle or another stop condition after interactive user confirmation. Terminal: `eng_sk /dreamon run --until-idle`.
- `/dreamon run engine` — Run or resume one iteration for the specified area. Terminal: `eng_sk /dreamon run engine`.
- `/dreamon on` — Enable continuous operation without starting an iteration. Terminal: `eng_sk /dreamon on`.
- `/dreamon on analyse engine` — Enable continuous operation for an area or enable a stage for the project or area. Terminal: `eng_sk /dreamon on analyse engine`.
- `/dreamon off` — Stop automatic triggers and preserve recoverable progress. Terminal: `eng_sk /dreamon off`.
- `/dreamon off propose engine` — Stop automatic operation for an area or disable a stage for the project or area. Terminal: `eng_sk /dreamon off propose engine`.
- `/dreamon capture engine` — Capture available activity and pending events once. Terminal: `eng_sk /dreamon capture engine`.
- `/dreamon consolidate engine` — Consolidate existing records once. Terminal: `eng_sk /dreamon consolidate engine`.
- `/dreamon analyse engine` — Analyse existing consolidated evidence once. Terminal: `eng_sk /dreamon analyse engine`.
- `/dreamon propose engine` — Investigate findings and prepare proposals once. Terminal: `eng_sk /dreamon propose engine`.
- `/dreamon implement engine` — Apply eligible proposals and verify their effects once. Terminal: `eng_sk /dreamon implement engine`.
- `/dreamon fix engine` — Use the same implementation path and checks as implement. Terminal: `eng_sk /dreamon fix engine`.
- `/dreamon status engine` — Show saved and effective settings, sources, stage, remaining resources, reader positions, unresolved work and stop reasons. Terminal: `eng_sk /dreamon status engine`.
- `/dreamon review engine` — Inspect private observations, prior remedies, missing evidence and decisions without starting another iteration. Terminal: `eng_sk /dreamon review engine`.
- `/dreamon stats engine` — Read measures, coverage, expenditure, improvements and regressions. Terminal: `eng_sk /dreamon stats engine`.
- `/dreamon report` — Render cumulative evidence in Markdown and JSON. Terminal: `eng_sk /dreamon report`.
- `/dreamon report engine` — Render existing evidence for an area, named stage or recorded iteration ID in Markdown and JSON. Terminal: `eng_sk /dreamon report engine`.
- `/dreamon report analyse engine` — Render existing evidence for an area, named stage or recorded iteration ID in Markdown and JSON. Terminal: `eng_sk /dreamon report analyse engine`.
- `/dreamon report 0123456789abcdef0123456789abcdef` — Render existing evidence for an area, named stage or recorded iteration ID in Markdown and JSON. Terminal: `eng_sk /dreamon report 0123456789abcdef0123456789abcdef`.
- `/eng_sk_dreamon status` — Show for each area: on or off, the last iteration, the issues with the highest count and the change of the last iteration. Show the waiting entries of each reader of the project log. The command writes nothing. Terminal: `eng_sk /eng_sk_dreamon status`.
- `/eng_sk_dreamon on engine` — Turn the improvement of one area on: engine, project, memory or knowledge. The command starts no iteration. Each area is off until this command. Terminal: `eng_sk /eng_sk_dreamon on engine`.
- `/eng_sk_dreamon off engine` — Turn the improvement of one area and its automatic mode off. Each file stays, and a running iteration goes on to its end. Terminal: `eng_sk /eng_sk_dreamon off engine`.
- `/eng_sk_dreamon run engine` — Start one iteration of an area that is on, or continue its unfinished iteration. The command starts no agent. The reply gives the next command. Terminal: `eng_sk /eng_sk_dreamon run engine`.
- `/eng_sk_dreamon auto on engine` — Let the prompt hook and the session hook collect the events and compact the project log. Both steps are programs and send no model request. The command needs an area that is on and the event capture. Terminal: `eng_sk /eng_sk_dreamon auto on engine`.
- `/eng_sk_dreamon auto off engine` — End the automatic mode of one area. The area stays on. Terminal: `eng_sk /eng_sk_dreamon auto off engine`.
- `/eng_sk_dreamon review` — Show each proposal with its evidence, its test, its expected gain and one case against it. The field missing names each absent part. The command writes nothing. Terminal: `eng_sk /eng_sk_dreamon review`.
- `/eng_sk_dreamon stats` — Show the measures of the iterations, the improvements and the regressions, and write one local HTML page. Terminal: `eng_sk /eng_sk_dreamon stats`.
- `/eng_sk_dreamon share patch` — Show the fields of the record. With the record, write a patch file from a reviewed COMMON change after a privacy test. Terminal: `eng_sk /eng_sk_dreamon share patch`.
- `/eng_sk_dreamon share pr` — Show the fields of the record. With the record, show the exact text and diff, and open or prepare the pull request after the approval of the user. The command pushes nothing. Terminal: `eng_sk /eng_sk_dreamon share pr`.
