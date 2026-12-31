# Recovering the task context for an engineering check

A project caller can supply a short request with an existing stage reference. The [prepare operation](harness.md) looks up the current route and checks the stage identity. The caller still supplies the request ID, operation inputs and any permissions that the procedure requires.

For a prompt route, the caller can supply `task_context.current_task` with a current request ID, project and receipt digest. The caller can also supply a revision. The hook checks the project, actor, session, recorded task, subject and operation against the current journal before it links the prompt to that task. The hook rejects a supplied revision that conflicts with the journal and takes a response's prior revision from the journal. A stale or conflicting reference appears in `message_interpretation.context.unresolved`; it grants no permission. A `plan_reference` also needs the current project, actor, session, path and file digest. The hook uses the verified plan for a request such as “now check plan” and marks a changed plan unresolved. The caller can recover by sending the current reference in a later prompt. The hook preserves independent questions and restrictions while one reference remains unresolved.

For example, a test stage can use the interface from its measurement prerequisite, the function from its own observation and the occurrence from a common record. A separate inspection can use another function on the same route. A different function in that inspection does not change the test.

```mermaid
flowchart LR
    ref[Route ID, revision and stage] --> path[Stage and prerequisites]
    path --> pins[Applicable observations]
    common[Common route evidence] --> pins
    pins --> context[Function, interface and occurrence]
    context --> questions[Procedure questions]
    context --> recall[Task recall scope]
    impact[Partial dependency evidence] --> affected[Downstream checks with unknown impact]
```

## Agent procedure

Use the current route reference. Inspect `functional_context.sources` for each recovered value and `question_coverage` for the questions that the operation must answer. Check conflicting observations against their originals. Supply missing evidence at its own stage and repeat preparation under the applicable authorization. A recalled pointer grants no permission to run an operation.

The planner treats an observation that no stage claims as common route evidence. List an observation under each stage that needs it when several independent stages share it. The planner follows incomplete dependency coverage through every downstream link, including cycles and branches that converge. Check the source revision and complete the affected impact lookup before relying on its results. Independent stages retain their own coverage.
## Reconsider a goal after an observed change

Use the exact goal revision and operation receipt for an observed failure or verified correction. A failure records the investigation on its own goal revision. Reconsider the affected goal after a verified correction and preserve other goals and prior source pins. Keep the requested activity, its evidence and its authority in separate fields. A displayed activity vector orders optional help and leaves permission checks with the normal caller.

A stop narrows the active goal within the project journal transaction. Recheck the goal revision and current permission before admitting work or publishing its result. Preserve late observations under their original claim and expose pending delivery independently of effect admission. See [goal transitions and recovery](harness.md#read-goal-transitions-and-delivery-state).

An optional `handoff_scope` on a planning request records preservation requirements, unresolved choices and exact graph roots. The plan reports stage prerequisites, required observations and reviewers. It can add a bounded reverse trace from an authorized compatible project graph. Missing graph evidence leaves the planned stage and its remaining checks available. A handoff map proposes work without dispatching it. Use [the plan-bound handoff](harness.md#check-a-plan-bound-handoff) to check a later return against its original scope.
