/** Record Pi subagent response usage in the parent Pi session. */

function modelOf(value: unknown) {
  if (typeof value !== "string") return [null, null] as const;
  const slash = value.indexOf("/");
  return slash > 0 && slash < value.length - 1 ? [value.slice(0, slash), value.slice(slash + 1)] as const : [null, null] as const;
}

export default function (pi: any) {
  const recorded = new Set<string>();
  pi.on("tool_result", (event: any) => {
    if (event.toolName !== "subagent") return;
    const results = event.details?.results;
    if (!Array.isArray(results)) return;
    for (const result of results) {
      const fallback = modelOf(result?.model);
      for (const message of Array.isArray(result?.messages) ? result.messages : []) {
        if (message?.role !== "assistant" || !message.usage) continue;
        const provider = typeof message.provider === "string" ? message.provider : fallback[0];
        const model = typeof message.model === "string" ? message.model : fallback[1];
        const key = `${event.toolCallId ?? ""}:${message.responseId ?? ""}`;
        if (!provider || !model || !message.responseId || recorded.has(key)) continue;
        recorded.add(key);
        pi.appendUsage({ kind: "subagent", provider, model, usage: message.usage,
          note: typeof result.agent === "string" ? result.agent : undefined });
      }
    }
  });
}
