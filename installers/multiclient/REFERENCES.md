# Setup and client discovery references

Checked 2026-12-04 for the project-setup design. These sources document formats and behavior; they do not prove that a particular installed client activated a skill.

## Installer and portable skill format

- Skills CLI: https://www.skills.sh/docs/cli
- Skills CLI commands: https://github.com/vercel-labs/skills/blob/main/docs/commands.md
- Agent Skills specification: https://agentskills.io/specification
- 3dmodeling packaging procedure and package lifecycle tests: supplied `tmp_skills.zip`, `tmp_skills/3dmodeling/docs/skill-packaging.md` and `tmp_skills/3dmodeling/tests/test_skill_packages.py`; archive SHA-256 `2435dd9a323a08f8053c27faa81a21bbb44ce81a2193d6f43c3bebe8cf93a885`.

## Client discovery references

- OpenAI Codex `AGENTS.md`: https://developers.openai.com/codex/agent-configuration/agents-md
- OpenAI Codex skills: https://developers.openai.com/codex/build-skills
- Anthropic Claude Code project memory: https://docs.anthropic.com/en/docs/claude-code/memory
- Anthropic Claude Code skills: https://docs.anthropic.com/en/docs/claude-code/skills
- Pi skills: https://docs.pi.dev/latest/skills
- Pi SDK context-file example, including AGENTS.md: https://github.com/badlogic/pi-mono/tree/main/packages/coding-agent/examples/sdk
- OpenCode skills: https://opencode.ai/docs/skills/
- Gemini CLI project `GEMINI.md`: https://geminicli.com/docs/cli/gemini-md/
- Gemini CLI skills: https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/using-agent-skills.md
- GitHub Copilot CLI skills: https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills
- GitHub Copilot Agent Skills: https://docs.github.com/en/copilot/concepts/customizations/agent-skills
- Zed Agent Skills: https://zed.dev/docs/ai/skills
- Zed Agent instructions: https://zed.dev/docs/ai/instructions
- Kiro Agent Skills: https://kiro.dev/docs/skills/
- Kiro steering for web/IDE/CLI: https://kiro.dev/docs/web/steering
- Continue rules: https://docs.continue.dev/customize/rules
- Cline skills: https://docs.cline.bot/customization/skills
- Cline CLI: https://docs.cline.bot/cli/cli-reference
- Cursor 2.4 release notes (Agent Skills introduced): https://cursor.com/changelog/2-4
- Aider conventions: https://aider.chat/docs/usage/conventions.html

## Limit

The Skills CLI agent target is an installation-path adapter. It is not a client launcher, client permission system, or proof of model-visible discovery. Client-specific task behavior remains a separate qualification step in `adapter/COMPATIBILITY.md`.
