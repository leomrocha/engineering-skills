# Recovering the task context for an engineering check

A project caller can supply a short request with an existing stage reference. The [prepare operation](harness.md) looks up the current route and checks the stage identity. The caller still supplies the request ID, operation inputs and any permissions that the procedure requires.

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
