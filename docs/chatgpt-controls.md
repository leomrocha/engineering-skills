# ChatGPT command guidance and local execution

[Engineering Skills](../README.md) › [Setup and client controls](../DOCUMENTATION.md#setup-and-client-controls)

Build the portable files from the Engineering Skills checkout. Supply a new output directory outside the checkout.

```sh
uv run --offline --no-sync --no-cache python -B installers/native/chatgpt_controls.py DEST
```

The builder writes `DEST/engineering-controls.zip`, `DEST/workspace/skills/` and `DEST/engineering-controls.md`. The ZIP contains one root plugin manifest and the 15 public command skills. The individual folders use the same skill content. Choose one workspace discovery route to avoid duplicate entries. The operator uses the private workspace skill upload or private Plugin Creator where the workspace offers it. Keep the ZIP local. The Markdown card supplies the same guidance when neither picker is available.

1. **Find a command**

   Try `/`, `/eng_sk_` and the complete command, then try the skill picker and `@` search. Retain the selected label and inserted text or attachment. Slash discovery and picker discovery each require a client observation.

2. **Apply the requested change**

   Select a public command and copy the exact slash line. For example, copy `/eng_sk_skills disable cad-model-repair`. Open a trusted terminal in the project and run `eng_sk menu`. Paste the line, inspect the scope and resolved target, then type the confirmation shown by the terminal. The menu presents a separate approval for host changes. Use `eng_sk control 'COMMAND' --record` with local standard input for a registration record.

3. **Read the local receipt**

   The menu records the action, scope, outcome, requested value, effective value, policy reason and recovery command. Share those fields manually. Keep project paths, approval digests, model service records and detailed status output local. A shared receipt describes the recorded result at application time. Use `AWAITING LOCAL ACTION` when the request has no local receipt and `LOCAL STATE UNKNOWN` for current settings without current local evidence.

The local handler makes zero model requests. Chat model use remains `UNKNOWN` without a client measurement. The portable files carry static help and use a manual terminal handoff.
