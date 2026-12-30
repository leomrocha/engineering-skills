// Engineering Skills in the Pi host: the tools of the action service, the context of the prompt hook and one record of each state.
// Start: pi -e PACKAGE/installers/multiclient/adapter/pi/engineering-skills.ts
// contracts/engineering-commands.json states each tool. The action service gives the list, and this file names no input.
import { spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { lstatSync, readdirSync, readFileSync, readlinkSync, realpathSync, statSync } from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const NAME = "engineering-skills";
const TRUST = "engineering-trust";
const START_LIMIT = 120_000; // Milliseconds for the start of the service and for one prompt hook. A tool call has no limit.
const SELF = realpathSync(fileURLToPath(import.meta.url));
const PACKAGE = resolve(dirname(SELF), "../../../..");

const digest = (data: string | Uint8Array) => createHash("sha256").update(data).digest("hex");
const measure = (text: string) => ({ digest: digest(text), characters: [...text].length, utf8Bytes: Buffer.byteLength(text, "utf8") });
const reasonOf = (error: any) => String(error?.message ?? error);
const within = (path: string, folder: string) => path.startsWith(folder + sep);
// Pi loads this file again for each new session. The approvals belong to the process.
const run: { started: boolean; approved: Set<string> } = ((globalThis as any)[Symbol.for(NAME)] ??= { started: false, approved: new Set() });

/** The runtime of a project: its binding file, the digest of that file and the digest of all code that the binding selects. */
type Runtime = { binding: string; file: string; code: string };

/** Start the launcher with the runtime that the user approved, or with this package. A later binding file changes neither. */
function start(operation: string[], cwd: string, runtime: Runtime | null) {
  const launcher = [join(PACKAGE, "installers/native/launch.py"), "--binding", runtime?.file ?? "none", ...operation];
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

const read = new Map<string, any>();

/** Return the SHA-256 of a file. A file with the same identity, size and times is not read again. */
function fileDigest(path: string) {
  const { dev, ino, size, mtimeNs, ctimeNs } = statSync(path, { bigint: true });
  const stamp = [dev, ino, size, mtimeNs, ctimeNs].join();
  if (read.get(path)?.stamp !== stamp) read.set(path, { stamp, value: digest(readFileSync(path)) });
  return read.get(path).value;
}

/** Return the runtime that a binding file selects. The digest covers the binding, the runner and each file of the runtime folder. */
function runtimeOf(binding: string): Runtime {
  const folder = dirname(binding), project = dirname(folder);
  const runtime = realpathSync(join(project, JSON.parse(readFileSync(binding, "utf8")).runtime_path));
  if (!within(runtime, project)) throw new Error("the folder of the runtime does not stand below the project folder");
  const rows: string[] = [];
  const visit = (path: string) => {
    for (const entry of readdirSync(path, { withFileTypes: true }).sort((a, b) => (a.name < b.name ? -1 : 1))) {
      const child = join(path, entry.name);
      if (entry.isDirectory()) visit(child);
      else if (entry.isFile()) rows.push(child, fileDigest(child));
      else if (entry.isSymbolicLink()) rows.push(child, readlinkSync(child), statSync(child, { throwIfNoEntry: false })?.isFile() ? fileDigest(child) : "");
    }
  };
  visit(runtime);
  const file = fileDigest(binding);
  return { binding, file, code: digest(JSON.stringify([binding, file, fileDigest(join(folder, "run.py")), ...rows])) };
}

/** Refuse a runtime that differs from the approved one. This package needs no approval: the user selected it with -e. */
function checkRuntime(runtime: Runtime | null, cwd: string) {
  if (!runtime) return;
  let present: string | null = null;
  try { present = runtimeOf(findBinding(cwd)!).code; } catch { /* An absent or unreadable runtime is not the approved one. */ }
  if (present !== runtime.code) throw Object.assign(new Error(`the runtime of ${runtime.binding} changed after its approval, and its present code does not run. `
    + "A new session asks for an approval of the present code"), { refused: true });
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
function promptHook(prompt: string, cwd: string, runtime: Runtime | null, session: string | null) {
  return new Promise<any>((done, fail) => {
    const child = start(["harness", ...(session ? ["--session", session] : []), "hook"], cwd, runtime);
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
    child.stdin.end(JSON.stringify({ hook_event_name: "UserPromptSubmit", prompt, ...(session ? { session_id: session } : {}) }));
  });
}

/** Ask the command hook for its answer on one shell command. Without an answer in 5 seconds and after a fault, the command runs. */
function commandHook(command: string, cwd: string, session: string | null, hasUI: boolean) {
  return new Promise<{ decision: string; text: string } | null>((done) => {
    const python = process.env.ENGINEERING_SKILLS_PYTHON ?? join(PACKAGE, ".venv/bin/python3");
    const child = spawn(python, ["-I", "-S", join(PACKAGE, "harness/command_hook.py"), "pi", PACKAGE], { cwd, stdio: ["pipe", "pipe", "ignore"], timeout: 5_000 });
    let out = "";
    child.on("error", () => done(null));
    child.stdin.on("error", () => {});
    child.stdout.setEncoding("utf8").on("data", (text) => (out += text));
    child.on("close", () => { try { done(JSON.parse(out)); } catch { done(null); } });
    child.stdin.end(JSON.stringify({ session_id: session, cwd, has_ui: hasUI, tool_input: { command } }));
  });
}

/** One process of the action service. It reads one line at a time, so each call waits for the earlier one. */
class Service {
  waiting = new Map<number, any>();
  next = 0;
  ended: string | null = null;
  child: any;

  constructor(cwd: string, runtime: Runtime | null, session: string | null) {
    let error = "";
    this.child = start(session ? ["harness", "--session", session, "mcp"] : ["actions"], cwd, runtime);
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
  let context: any = null, runtime: Runtime | null = null, named = false, begun = false;
  let session: string | null = null;
  // Context of each prompt that waited behind a run. `at` is the time of its own user message, and null before that message.
  let late: { prompt: string; since: number; at: number | null; message: any }[] = [];
  const names = new Set<string>();
  const identity = randomUUID();
  const pendingNotes: any[] = [];
  let sequence = 0, missingReceipt = false;

  function note(event: string, data: any = {}) {
    pendingNotes.push({ event, ...data, receipt: `${identity}:${++sequence}` });
    while (pendingNotes.length) {
      try {
        pi.appendEntry(NAME, pendingNotes[0]);
      } catch {
        if (!missingReceipt) console.error("Engineering Skills host receipt append unavailable.");
        missingReceipt = true;
        return;
      }
      pendingNotes.shift();
    }
    missingReceipt = false;
  }

  function sessionOf(ctx: any) {
    const id = ctx?.sessionManager?.getSessionId?.();
    return typeof id === "string" && /^[a-z0-9._-]{1,128}$/i.test(id) ? id : null;
  }

  function contextCurrent(ctx: any) {
    if (!active || typeof ctx?.cwd !== "string") return false;
    if (sessionOf(ctx) !== session) {
      note("context_unavailable", { reason: "session changed before host delivery" });
      return false;
    }
    try {
      checkRuntime(runtime, ctx.cwd);
      return true;
    } catch {
      note("context_unavailable", { reason: "runtime changed before host delivery" });
      return false;
    }
  }

  /** Show a text to the user. Pi has no output for a message in the print modes, so the standard error gets it too. */
  function tell(ctx: any, event: string, content: string) {
    if (ctx.isIdle()) pi.sendMessage({ customType: NAME, content, display: true, details: { event } });
    else if (ctx.hasUI) ctx.ui.notify(content, "warning");
    if (!ctx.hasUI) console.error(content);
  }

  async function call(name: string, given: any, signal: any, ctx: any) {
    const cwd = ctx.cwd;
    let sent = false;
    const unknown = (reason: string) => `No reply of ${name}: ${reason}. ` + (sent
      ? "The effect of this call is unknown, and nothing repeats it. Read the record with eng_sk_status, or at the terminal with eng_sk status REQUEST_ID."
      : "The action service did not get this call.");
    const turn = last.then(async () => {
      if (signal?.aborted) throw new Error("the user stopped it");
      if (!active) throw new Error("the approved project action service is unavailable");
      if (sessionOf(ctx) !== session) throw Object.assign(new Error("the receiving host session changed"), { refused: true });
      checkRuntime(runtime, cwd); // A running service can still load a file of its runtime.
      if (!service || service.ended) {
        service = new Service(cwd, runtime, session);
        await service.open();
        checkRuntime(runtime, cwd);
        if (sessionOf(ctx) !== session) throw Object.assign(new Error("the receiving host session changed"), { refused: true });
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
    } catch (error: any) {
      return { content: [{ type: "text", text: unknown(reasonOf(error)) }], details: { ...details, outcome: error?.refused ? "refused" : "interrupted" } };
    }
    const content = row.error ? [{ type: "text", text: row.error.message }] : row.result.content;
    const value = row.error ? row.error.data : row.result.structuredContent;
    return { content, details: { request_id: value?.request_id ?? details.request_id, status: value?.status ?? null,
      digest: digest(content.map((part: any) => part.text).join("")), outcome: row.error || row.result.isError ? "refused" : "returned" } };
  }

  pi.registerFlag(TRUST, { description: "Run the Engineering Skills runtime that the project selects, for this run", type: "boolean", default: false });

  async function begin(ctx: any, found: Runtime | null, approved: boolean) {
    const ask = () => ctx.hasUI && ctx.ui.confirm("Engineering Skills", `The project selects its own runtime in ${found!.binding}. Run this code in this session?`);
    if (found && !approved && !(await ask())) {
      tell(ctx, "absent", `The Pi action-service attachment did not start. The project selects its own runtime in ${found.binding}, and this Pi session has no approval for that runtime. The normal eng_sk terminal route selects and verifies the binding independently of this Pi attachment; this notice grants no permission on that route. The terminal route still requires owner authorization and its existing checks. Start Pi with --${TRUST} at the end of the command to approve this code for one run.`);
      return;
    }
    runtime = found;
    active = true;
    try {
      checkRuntime(runtime, ctx.cwd);
      service = new Service(ctx.cwd, runtime, session);
      const tools = await service.open();
      // Approve only the exact code that this process opened.
      checkRuntime(runtime, ctx.cwd);
      if (runtime) run.approved.add(runtime.code);
      note("tools_listed", { count: tools.length });
      for (const { name, description, inputSchema } of tools) {
        names.add(name);
        pi.registerTool({ name, label: name, description, parameters: inputSchema,
          execute: (_id: string, given: any, signal: any, _update: any, now: any) => call(name, given, signal, now) });
      }
      note("tools_registered", { count: names.size });
      if (!tools.length) tell(ctx, "absent", "The action service offers no tool: engineering-actions is disabled in this project.");
    } catch (error) {
      active = false;
      service?.close();
      service = null;
      tell(ctx, "absent", `The tools of Engineering Skills are absent: ${reasonOf(error)}`);
    }
  }

  pi.on("session_start", async (event: any, ctx: any) => {
    if (begun) return; // The RPC mode of Pi gives this event two times for a new session.
    begun = true;
    session = sessionOf(ctx);
    const reason = ["startup", "reload", "new", "resume", "fork"].includes(event.reason) ? event.reason : null;
    note("session_started", { reason, journal_scope: session ? "session" : "project", journal_session: session });
    // The words of the start command approve the code that is present at the start of the process.
    const binding = findBinding(ctx.cwd), first = !run.started;
    run.started = true;
    let found: Runtime | null = null;
    try {
      if (binding) found = runtimeOf(binding);
    } catch (error) {
      tell(ctx, "absent", `Engineering Skills did not start. The project selects its own runtime in ${binding}, and this runtime is not usable: ${reasonOf(error)}`);
      return;
    }
    const approved = !found || run.approved.has(found.code) || (first && selected(pi, found.binding));
    ready = begin(ctx, found, approved);
    // The RPC mode of Pi reads the answer of the user after this event. The first prompt waits for the answer.
    if (approved || !ctx.hasUI) await ready;
  });

  // The value that `execute` returns keeps the details. A thrown error loses them.
  pi.on("tool_result", (event: any) => ["refused", "interrupted"].includes(event.details?.outcome) && names.has(event.toolName)
    ? { isError: true } : undefined);

  // Pi has no field for a warning before a command, so the text of the hook goes into the result of the command.
  const warnings = new Map<string, string>();
  pi.on("tool_call", async (event: any, ctx: any) => {
    if (event.toolName !== "bash") return undefined;
    try {
      const found = await commandHook(event.input.command, ctx.cwd, sessionOf(ctx), Boolean(ctx.hasUI));
      if (found?.decision === "warn") warnings.set(event.toolCallId, found.text);
      else if (found?.decision === "stop") return { block: true, reason: found.text };
      else if (found?.decision === "ask" && !(await ctx.ui.confirm("Engineering Skills", `${found.text}\n\n${event.input.command}`)))
        return { block: true, reason: "The owner refused this command. Go on with the other work, and name this command in your report." };
    } catch { /* Pi stops a command after an error of this function. A fault of the hook lets the command run. */ }
    return undefined;
  });
  pi.on("tool_result", (event: any) => {
    const text = warnings.get(event.toolCallId);
    warnings.delete(event.toolCallId);
    return text ? { content: [...event.content, { type: "text", text }] } : undefined;
  });

  pi.on("input", async (event: any, ctx: any) => {
    const prompt = measure(event.text);
    let content: string | undefined;
    await ready;
    context = null;
    if (active) {
      if (!runtime && !named && findBinding(ctx.cwd)) {
        named = true;
        tell(ctx, "binding", `The project selects its own runtime since the start of this session. This session keeps the package of its start. A new session asks for an approval of the runtime of the project, or takes --${TRUST} at the end of the command.`);
      }
      try {
        checkRuntime(runtime, ctx.cwd);
        const reply = await promptHook(event.text, ctx.cwd, runtime, session);
        if (reply.decision === "block") {
          note("control", prompt);
          tell(ctx, "control", reply.reason);
          return { action: "handled" };
        }
        content = reply.hookSpecificOutput?.additionalContext;
        if (typeof content === "string") note("hook_context_received", { prompt: prompt.digest, ...measure(content) });
      } catch (error) {
        note("context_unavailable", { reason: "the prompt hook did not supply context" });
        tell(ctx, "context_unavailable", `context unavailable: ${reasonOf(error)}`);
      }
    } else {
      note("context_unavailable", { reason: "the Engineering Skills action service is unavailable" });
      tell(ctx, "context_unavailable", "context unavailable: the Engineering Skills action service is unavailable");
    }
    const idle = ctx.isIdle();
    note("queued", { ...prompt, state: idle ? "idle" : "busy" });
    // Without a waiting prompt, a context that found no message belongs to a prompt that the user took back.
    if (idle && !ctx.hasPendingMessages()) late = late.filter((row) => row.at !== null);
    if (content && idle) context = contextMessage(content);
    else if (content) late.push({ prompt: prompt.digest, since: Date.now(), at: null, message: contextMessage(content) });
  });

  pi.on("before_agent_start", (_event: any, ctx: any) => {
    const message = context;
    context = null;
    if (!message || !contextCurrent(ctx)) return undefined;
    note("hook_context_selected", measure(message.content));
    return { message };
  });

  // The model gets no reply of a control, and it gets the context of a waiting prompt directly after that prompt.
  pi.on("context", (event: any, ctx: any) => {
    const messages: any[] = [];
    const current = late.length > 0 && contextCurrent(ctx);
    if (late.length && !current) late = [];
    for (const message of event.messages) {
      if (message.customType === NAME && message.details?.event === "control") continue;
      messages.push(message);
      if (!late.length || message.role !== "user") continue;
      const prompt = digest(userText(message)), same = late.filter((row) => row.prompt === prompt);
      let added = same.find((row) => row.at === message.timestamp);
      if (!added && (added = same.find((row) => row.at === null && row.since <= message.timestamp))) {
        added.at = message.timestamp;
        note("instructions", { ...added.message.details, prompt });
        note("hook_context_selected", { prompt, ...measure(added.message.content) });
      }
      if (added) messages.push({ role: "custom", timestamp: message.timestamp, ...added.message });
    }
    return { messages };
  });

  pi.on("before_provider_request", (event: any, ctx: any) => {
    const tools = (event.payload.tools ?? []).map((tool: any) => tool.function?.name ?? tool.name).filter(Boolean);
    note("request", { provider: ctx.model?.provider ?? null, model: ctx.model?.id ?? null, endpoint: endpoint(ctx.model?.baseUrl),
      ...measure(JSON.stringify(event.payload)), tools });
  });
  pi.on("after_provider_response", (event: any) => note("response", { status: event.status }));
  pi.on("tool_execution_end", (event: any) => note("tool_completed", {
    toolCallId: event.toolCallId ?? null,
    toolName: event.toolName ?? null,
    parentToolCallId: event.parentToolCallId ?? null,
    isError: Boolean(event.isError),
    durationMs: typeof event.durationMs === "number" ? event.durationMs : null,
  }));
  // Pi gives no event for the requests of a compaction. A compaction that fails leaves no other entry.
  pi.on("session_before_compact", () => note("compaction"));
  pi.on("agent_end", (event: any) => note("run_completed", {
    stopReason: event.messages.filter((message: any) => message.role === "assistant").pop()?.stopReason ?? null }));
  pi.on("agent_settled", (event: any) => note("agent_settled", { aborted: event.aborted === true }));
  pi.on("session_shutdown", (_event: any, ctx: any) => {
    const idle = ctx.isIdle(), waiting = ctx.hasPendingMessages();
    try {
      note(idle && !waiting ? "session_settled" : "session_ended", { idle, waiting });
    } finally {
      active = false;
      context = null;
      late = [];
      service?.close();
    }
  });
}
