---
name: eng_sk_dreamon
description: "Terminal: 0 model requests. DreamOn: improve the engine, the project, the memory or the knowledge bases."
---

# eng_sk_dreamon

Answer with command guidance only. Show the relevant exact example, its effect and the terminal route. The operator runs the command in the project terminal. Apply host previews in `eng_sk menu`. The local control handler makes zero model requests. A skill attachment or free-text planning request can start a chat turn. Chat model use is UNKNOWN without measurement.

A bound project without the program `eng_sk` has the same command in this form: `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/eng_sk.py /eng_sk_status`.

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
