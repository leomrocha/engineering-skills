# Design references checked for this candidate

- Agent Skills directory/`SKILL.md` requirements: [Agent Skills specification](https://agentskills.io/specification).
- Skill listing, installation, telemetry opt-out: [Skills CLI reference](https://www.skills.sh/docs/cli).
- Project-local installation, agent target, copy mode, `skills-lock.json`, restore, upgrade and remove options: [skills CLI command documentation](https://github.com/vercel-labs/skills/blob/main/docs/commands.md). This candidate pins npm package 1.10.0 rather than tracking a moving CLI version.
- Codex project instruction discovery and precedence: [Custom instructions with AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md). The page documents root-to-current-directory discovery and one instruction file per directory; this candidate did not qualify every Codex host.

The product documentation provides the mechanics used by the adapter. It does not establish that a given installed skill will be selected for an arbitrary prompt. The candidate archive contains the live-agent check receipts.
