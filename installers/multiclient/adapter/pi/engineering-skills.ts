// Engineering Skills in the Pi host: the tools of the action service, the context of the prompt hook and one record of each state.
// Start: pi -e PACKAGE/installers/multiclient/adapter/pi/engineering-skills.ts
// contracts/engineering-commands.json states each tool. The action service gives the list, and this file names no input.
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { lstatSync, readFileSync, realpathSync } from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const NAME = "engineering-skills";
const TRUST = "engineering-trust";
const START_LIMIT = 120_000; // Milliseconds for the start of the service and for one prompt hook. A tool call has no limit.
const SELF = realpathSync(fileURLToPath(import.meta.url));
const PACKAGE = resolve(dirname(SELF), "../../../..");

const digest = (text: string) => createHash("sha256").update(text).digest("hex");
const measure = (text: string) => ({ digest: digest(text), characters: [...text].length });
const reasonOf = (error: any) => String(error?.message ?? error);
const within = (path: string, folder: string) => path.startsWith(folder + sep);

function start(operation: string[], cwd: string) {
  const launcher = [join(PACKAGE, "installers/native/launch.py"), ...operation];
  const python = process.env.ENGINEERING_SKILLS_PYTHON;
  return python
    ? spawn(python, ["-B", ...launcher], { cwd })
    : spawn("uv", ["run", "--no-sync", "--offline", "--no-cache", "--project", PACKAGE, "python", "-B", ...launcher], { cwd });
}

/** Return the binding file of the project, as harness/state.py finds it. */
function findBinding(cwd: string) {
  for (let folder = realpathSync(cwd); ; folder = dirname(folder)) {
    const binding = join(folder, ".engineering-skills/binding.json");
    try {
      lstatSync(binding);
      return binding;
    } catch {
      if (folder === dirname(folder)) return null;
    }
  }
}

/** True when the user started this file from the runtime of the binding. The runtime must stand beside the binding file. */
function ownRuntime(binding: string) {
  try {
    const project = dirname(dirname(binding));
    const runtime = realpathSync(join(project, JSON.parse(readFileSync(binding, "utf8")).runtime_path));
    return within(runtime, dirname(binding)) && within(SELF, runtime);
  } catch {
    return false;
  }
}

/** True when the user already selected the code of the binding for this run. */
function selected(pi: any, binding: string) {
  if (ownRuntime(binding)) return true;
  // Pi gives true for each value of a boolean flag, also for =false.
  const stated = process.argv.filter((word) => word.startsWith(`--${TRUST}=`));
  return pi.getFlag(TRUST) === true && stated.every((word) => word === `--${TRUST}=true`);
}

/** Run the prompt hook of the launcher for one prompt. */
function promptHook(prompt: string, cwd: string) {
  return new Promise<any>((done, fail) => {
    const child = start(["harness", "hook"], cwd);
    let out = "", error = "";
    const timer = setTimeout(() => { child.kill(); fail(new Error("the prompt hook gave no reply in 120 seconds")); }, START_LIMIT);
    child.on("error", (cause) => { clearTimeout(timer); fail(cause); });
    child.stdin.on("error", () => {});
    child.stdout.setEncoding("utf8").on("data", (text) => (out += text));
    child.stderr.setEncoding("utf8").on("data", (text) => (error += text));
    child.on("close", (code) => {
      clearTimeout(timer);
      try {
        if (code !== 0) throw new Error();
        done(JSON.parse(out));
      } catch {
        fail(new Error(error.trim().split("\n").pop() || `the prompt hook ended with code ${code}`));
      }
    });
    child.stdin.end(JSON.stringify({ hook_event_name: "UserPromptSubmit", prompt }));
  });
}

/** One process of the action service. It reads one line at a time, so each call waits for the earlier one. */
class Service {
  waiting = new Map<number, any>();
  next = 0;
  ended: string | null = null;
  child: any;

  constructor(cwd: string) {
    let error = "";
    this.child = start(["actions"], cwd);
    this.child.stdin.on("error", () => {});
    this.child.stderr.setEncoding("utf8").on("data", (text: string) => (error = (error + text).slice(-10_000)));
    this.child.on("error", (cause: any) => this.stop(reasonOf(cause)));
    this.child.on("close", (code: any) => this.stop(error.trim().split("\n").pop() || `the action service ended with code ${code}`));
    createInterface({ input: this.child.stdout }).on("line", (line) => {
      let row: any;
      try { row = JSON.parse(line); } catch { return; }
      this.waiting.get(row.id)?.done(row);
      this.waiting.delete(row.id);
    });
  }

  stop(reason: string) {
    this.ended ??= reason;
    for (const { fail } of this.waiting.values()) fail(new Error(this.ended));
    this.waiting.clear();
  }

  send(row: any) {
    this.child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...row }) + "\n");
  }

  ask(method: string, params: any = {}) {
    return new Promise<any>((done, fail) => {
      if (this.ended) return fail(new Error(this.ended));
      const id = this.next++;
      this.waiting.set(id, { done, fail });
      this.send({ id, method, params });
    });
  }

  async open() {
    const timer = setTimeout(() => { this.stop("the action service gave no reply in 120 seconds"); this.child.kill(); }, START_LIMIT);
    try {
      await this.ask("initialize");
      this.send({ method: "notifications/initialized" });
      const { result, error } = await this.ask("tools/list");
      if (error) throw new Error(error.message);
      return result.tools;
    } finally {
      clearTimeout(timer);
    }
  }

  /** Close the input and send no signal: a started run ends and reaches the journal. */
  close() {
    this.child.stdin.end();
    for (const part of [this.child, this.child.stdout, this.child.stderr]) part.unref?.();
  }
}

/** Return the IDs that a context of the prompt hook states. */
function stated(context: string) {
  const obligations = new Set<string>(), references: any[] = [];
  for (const line of context.split("\n")) {
    let row: any;
    try { row = JSON.parse(line.slice(line.indexOf("{"))); } catch { continue; }
    for (const id of row.obligation_ids ?? []) obligations.add(id);
    for (const { id } of [...(row.obligations ?? []), ...(row.work?.obligations ?? [])]) if (id) obligations.add(id);
    references.push(...(row.skill_references ?? []));
  }
  return { obligation_ids: [...obligations], skill_references: references };
}

const contextMessage = (content: string) =>
  ({ customType: NAME, content, display: true, details: { event: "instructions", ...measure(content), ...stated(content) } });
const userText = (message: any) => typeof message.content === "string" ? message.content
  : message.content.filter((part: any) => part.type === "text").map((part: any) => part.text).join("");

function endpoint(address: any) {
  try {
    const host = new URL(address).hostname;
    return host === "localhost" || host === "[::1]" || /^127\./.test(host) ? "loopback" : "network";
  } catch {
    return null;
  }
}

export default function (pi: any) {
  let service: Service | null = null, active = false, last: Promise<any> = Promise.resolve(), ready: Promise<any> = last;
  let context: any = null;
  const late = new Map<string, any>(); // Context of a prompt that waits behind a run, by the digest of the prompt.
  const noted = new Set<string>(), names = new Set<string>();
  const note = (event: string, data: any = {}) => pi.appendEntry(NAME, { event, ...data });

  /** Show a text to the user. Pi has no output for a message in the print modes, so the standard error gets it too. */
  function tell(ctx: any, event: string, content: string) {
    if (ctx.isIdle()) pi.sendMessage({ customType: NAME, content, display: true, details: { event } });
    else if (ctx.hasUI) ctx.ui.notify(content, "warning");
    if (!ctx.hasUI) console.error(content);
  }

  async function call(name: string, given: any, signal: any, cwd: string) {
    let sent = false;
    const unknown = (reason: string) => `No reply of ${name}: ${reason}. ` + (sent
      ? "The effect of this call is unknown, and nothing repeats it. Read the record with eng_sk_status, or at the terminal with eng_sk status REQUEST_ID."
      : "The action service did not get this call.");
    const turn = last.then(async () => {
      if (signal?.aborted) throw new Error("the user stopped it");
      if (!service || service.ended) {
        service = new Service(cwd);
        await service.open();
      }
      sent = true;
      return service.ask("tools/call", { name, arguments: given });
    });
    last = turn.catch(() => {});
    const stopped = new Promise<any>((_, fail) => signal?.addEventListener("abort", () => fail(new Error("the user stopped it")), { once: true }));
    const details: any = { request_id: given?.request_id ?? null, status: null, digest: null };
    let row: any;
    try {
      row = await Promise.race([turn, stopped]);
    } catch (error) {
      return { content: [{ type: "text", text: unknown(reasonOf(error)) }], details: { ...details, outcome: "interrupted" } };
    }
    const content = row.error ? [{ type: "text", text: row.error.message }] : row.result.content;
    const value = row.error ? row.error.data : row.result.structuredContent;
    return { content, details: { request_id: value?.request_id ?? details.request_id, status: value?.status ?? null,
      digest: digest(content.map((part: any) => part.text).join("")), outcome: row.error || row.result.isError ? "refused" : "returned" } };
  }

  pi.registerFlag(TRUST, { description: "Run the Engineering Skills runtime that the project selects, for this run", type: "boolean", default: false });

  async function begin(ctx: any, binding: string | null) {
    const ask = () => ctx.hasUI && ctx.ui.confirm("Engineering Skills", `The project selects its own runtime in ${binding}. Run this code in this session?`);
    if (binding && !(await ask())) {
      tell(ctx, "absent", `Engineering Skills did not start. The project selects its own runtime in ${binding}, and this session has no approval for it. Start Pi with --${TRUST} at the end of the command to run this code for one run.`);
      return;
    }
    active = true;
    try {
      service = new Service(ctx.cwd);
      const tools = await service.open();
      for (const { name, description, inputSchema } of tools) {
        names.add(name);
        pi.registerTool({ name, label: name, description, parameters: inputSchema,
          execute: (_id: string, given: any, signal: any, _update: any, now: any) => call(name, given, signal, now.cwd) });
      }
      if (!tools.length) tell(ctx, "absent", "The action service offers no tool: engineering-actions is disabled in this project.");
    } catch (error) {
      tell(ctx, "absent", `The tools of Engineering Skills are absent: ${reasonOf(error)}`);
    }
  }

  pi.on("session_start", async (_event: any, ctx: any) => {
    const binding = findBinding(ctx.cwd);
    const unknown = binding && !selected(pi, binding) ? binding : null;
    ready = begin(ctx, unknown);
    // The RPC mode of Pi reads the answer of the user after this event. The first prompt waits for the answer.
    if (!unknown || !ctx.hasUI) await ready;
  });

  // The value that `execute` returns keeps the details. A thrown error loses them.
  pi.on("tool_result", (event: any) => ["refused", "interrupted"].includes(event.details?.outcome) && names.has(event.toolName)
    ? { isError: true } : undefined);

  pi.on("input", async (event: any, ctx: any) => {
    const prompt = measure(event.text);
    let content: string | undefined;
    await ready;
    context = null;
    if (active) {
      try {
        const reply = await promptHook(event.text, ctx.cwd);
        if (reply.decision === "block") {
          note("control", prompt);
          tell(ctx, "control", reply.reason);
          return { action: "handled" };
        }
        content = reply.hookSpecificOutput?.additionalContext;
      } catch (error) {
        tell(ctx, "context_unavailable", `context unavailable: ${reasonOf(error)}`);
      }
    }
    const idle = ctx.isIdle();
    note("queued", { ...prompt, state: idle ? "idle" : "busy" });
    if (content && idle) context = contextMessage(content);
    else if (content) late.set(prompt.digest, contextMessage(content));
  });

  pi.on("before_agent_start", () => {
    const message = context;
    context = null;
    return message ? { message } : undefined;
  });

  // The model gets no reply of a control, and it gets the context of a waiting prompt directly after that prompt.
  pi.on("context", (event: any) => {
    const messages: any[] = [];
    for (const message of event.messages) {
      if (message.customType === NAME && message.details?.event === "control") continue;
      messages.push(message);
      const prompt = late.size && message.role === "user" ? digest(userText(message)) : "";
      const added = late.get(prompt);
      if (!added) continue;
      messages.push({ role: "custom", timestamp: message.timestamp, ...added });
      if (!noted.has(prompt)) note("instructions", { ...added.details, prompt });
      noted.add(prompt);
    }
    return { messages };
  });

  pi.on("before_provider_request", (event: any, ctx: any) => {
    const tools = (event.payload.tools ?? []).map((tool: any) => tool.function?.name ?? tool.name).filter(Boolean);
    note("request", { provider: ctx.model?.provider ?? null, model: ctx.model?.id ?? null, endpoint: endpoint(ctx.model?.baseUrl),
      ...measure(JSON.stringify(event.payload)), tools });
  });
  pi.on("after_provider_response", (event: any) => note("response", { status: event.status }));
  pi.on("agent_end", (event: any) => note("run_completed", {
    stopReason: event.messages.filter((message: any) => message.role === "assistant").pop()?.stopReason ?? null }));
  pi.on("session_shutdown", (_event: any, ctx: any) => {
    const idle = ctx.isIdle(), waiting = ctx.hasPendingMessages();
    note(idle && !waiting ? "session_settled" : "session_ended", { idle, waiting });
    service?.close();
  });
}
