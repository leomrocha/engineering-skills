# Observe failures in Engineering Skills

Use `eng_sk capture on` to enable the project recorder. The owner-private capture configuration selects the evidence stream and the project log. `eng_sk capture off` stops new observations. `eng_sk capture todo` reads the incident and open TODO views from the evidence stream. The command keeps the evidence and project log unchanged. [Capture controls](harness.md#capture-workflow-evidence) · [Controlled language](controlled-language.md)

| Producer | Evidence |
| --- | --- |
| Session start and prompt submission | The active hook records actual route delivery. The prompt hook records recognized complaint signals and route failures. |
| Host tool and stop callbacks | Codex registers `PostToolUse` and `Stop`. The Claude plugin with the prompt hook adds `PostToolUseFailure`. The host must deliver the callback for the receiver to observe it. A failure of the hook command ends with exit code `0` and blocks no prompt, tool or stop. [Claude Code hook events](harness.md#claude-code-hook-events) · [Native hook registration](../installers/native/README.md) |
| CLI, MCP, internal tool and worker adapters | A typed outcome records the operation, source identity, outcome code, available thread and goal revisions. |
| Effect adapters | A producer that checks the effect can record its observed status and a same-scope verified retry. |
| Reply check | Deterministic rules find wording signals. The optional local English spaCy parser adds passive constructions. The check masks quoted examples and reports detector coverage. |

```mermaid
flowchart LR
    H[Host, tool, worker and effect outcomes] --> C[Owner-authorized capture]
    R[Reply check and optional local spaCy] --> C
    C --> E[Append-only evidence stream]
    C -->|Append fails| P[Owner-private pending store]
    P -->|Collect with original event identity| E
    E --> J[Group failed receipts by explicit project, host session and tool invocation]
    J --> L[Append-only project log]
    J --> T[Derived incident and TODO views]
```

A host that knows the tool invocation ID can set `ENGINEERING_SKILLS_TOOL_USE_ID` for one command process and pass the same host session with `eng_sk --session SESSION ...`. Use a fresh invocation ID for every attempt. The CLI consumes the variable before starting child processes. A matching `PostToolUseFailure` carries that `tool_use_id` and `session_id`. The incident and project log readers group the failed observations into one case. The TODO entry lists the separate command and callback receipts under `sources`. A verified remedy must match the specific receipt it cites. Without a shared identity the readers keep the reports separate. A missing callback supplies no evidence.

The same source identity, thread, channel and operation identify one occurrence within that invocation. Repeat delivery preserves the first record. A contradictory receipt creates a conflict and leaves the first record available. A new source identity can record recurrence. A verified retry links to the earlier occurrence only when both records share the project, session, channel, operation and goal revisions. A scoped acknowledgment appears in the derived view and leaves the occurrence open until a verified remedy arrives. The TODO view keeps unverified occurrences open. If recovery appends an occurrence after its remedy, the view links them by identity and matching scope after both records reach the stream. The project-log collector appends the checked correction after its original failure. If collection stops between those entries, the cursor resumes with the remaining corrections at the same evidence position.

The recorder stores scope and operational codes without copying error messages or tool data. The owner can separately enable `message_text` for private reply and complaint text. Complaint records then preserve the exact matched excerpt as a reversible JSON string. Wording signals and complaint excerpts provide evidence of language. Effect and authority claims require typed evidence from the owning operation.

If the evidence append fails and private state remains available, the recorder retains the occurrence under the original ID. Restore the authorized destination and run `eng_sk capture collect`. The recovery result identifies delivered and pending IDs. If both destinations fail, the notice identifies the affected event and requests replay of the original source ID after private state becomes available. The operation retains its own result. If the project log becomes unavailable after evidence append, restore the log and collect again. The event remains in the evidence stream.

When the host supplies `last_assistant_message` on `Stop`, the hook sends the final text through a private pipe to the collector. The collector checks it without waiting for another prompt. If the current transcript contains the same reply, the collector reuses its message ID. Otherwise the collector checks the callback text using a session and event identity. Without an event ID, the collector cannot recognize a repeated direct callback reliably. Text capture settings still control private excerpts.

For example, after a final reply, inspect `eng_sk capture status` for the `Stop` trigger and a completed reply check. Use `eng_sk capture todo` to locate findings. A callback with neither a reply nor a transcript records `host_reply_unavailable`. If an authorized transcript becomes available later, use `eng_sk capture collect --transcript PATH` to check it. A completed check does not establish that the recipient saw the answer.

The reply check reports `unavailable`, `input_exceeds_parser_limit` or `parser_error` when the spaCy parser cannot supply evidence. The check reports `no_english_passive_auxiliary` when the remaining text has no candidate auxiliary. Deterministic checks continue. An absent host callback leaves an evidence gap. An adapter that independently detects a missed expected callback can report `CALLBACK_MISSING`.


For a reply with a stable source event, the recorder identifies each wording finding by source, rule and referenced owner order. Adding another detector finding leaves existing occurrence IDs unchanged. Contradictory positions or counts append conflict evidence beside the original. If the private retry store is unavailable, the recorder attempts the approved primary append and exposes the occurrence ID if both destinations fail. The collector status counts completed checks by their linguistic detector result, including unavailable spaCy and checked replies with zero findings.
