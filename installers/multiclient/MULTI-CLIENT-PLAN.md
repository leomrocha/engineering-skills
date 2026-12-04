# Engineering Skills multi-client setup plan

This plan builds on the pinned Engineering Skills 0.5.23-r1 candidate. It does not change its source ZIP, SQLite database, prior candidate, prior parts, or existing project files.

## 1. Goals and scope

Install the existing seven skills for one explicitly selected client in one project. Setup stages a review plan first; it writes only after the user approves that exact plan. After setup, startup instructions help the agent classify the request, choose procedures and modes, use the existing router and local database when applicable, and request only missing project inputs or explicit action approval. No hook, global install, default setting, telemetry, publishing, or new skill is included.

## 2. Dependency packaging

Use the official `skills` CLI pinned in `tooling/package-lock.json` to discover, install, list, and restore skill copies. Do not create another skill copier. Python 3 runs the setup and package's optional scripts; text-only skill guidance remains usable without Python or SQLite. The project runtime is versioned and bound to the exact common database SHA-256. Private/project data stays outside the runtime.

## 3. Install lifecycle

Use `stage` to verify client, project, runtime, database, CLI version, and collision state, then copy a verified runtime into an external staging directory and emit a one-time plan token. Use `apply` only with that token. A separate disable plan previews exact files and hashes; `apply-disable` requires its token, removes only unchanged copies through the official CLI, and preserves edits, unrelated files, lock entries, and retained runtime versions.

## 4. Startup, routing, KB, and approvals

Client-specific project instruction files share one reviewed workflow. It distinguishes answer, audit, plan, and execution; selects role/mode from the task; invokes the existing router; uses the local database only after version and digest verification; treats missing facts as unknown; and carries scope, approvals, source/skill revisions, missing inputs, decision owner, and next step across handoffs. Each consequential action needs its own authorization. Installation does not grant action approval.

## 5. Client adapters

The setup adapter maps ten explicit official Skills CLI targets: Codex CLI, Claude Code, Pi, OpenCode, Gemini CLI, GitHub Copilot CLI, Zed, Kiro, Continue, and Cline. Setup paths and official discovery documentation are recorded separately from actual client launch or task behavior. Cursor, desktop, IDE, cloud, mobile, Aider, and other skills.sh clients remain individually classified in `adapter/COMPATIBILITY.md`; no client is called live-qualified without an observed client receipt.

## 6. Functional qualification

Run project-scope installs in disposable directories, including clean and preconfigured projects, restoration, repeated setup, disable/rollback, collisions, and project isolation. For Codex, use `codex debug prompt-input` with separate on/off fixtures and an isolated writable `CODEX_HOME`; this verifies model-visible prompt inputs, not model selection or live task execution. Run fresh task-only client cases only when the client is installed and its required authorized runner is available. Direct CLI install results and simulated prompts are not live client qualification.
