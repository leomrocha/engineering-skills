# Local engineering launcher

[Engineering Skills](../README.md) › [Setup and client controls](../DOCUMENTATION.md#setup-and-client-controls)

Use the source checkout and its existing Python environment. The local installer writes the command `~/.local/bin/eng_sk`. The command runs the [native launcher](../installers/native/launch.py) offline. An existing project binding takes precedence over checkout code. Upgrade an older binding through [project setup](../installers/multiclient/README.md) if it lacks the requested command.

Run from the checkout. Choose a new private stage path. The preview lists managed paths, previous contents and new contents by digest. Keep the stage for interruption recovery and rollback.

```sh
tool=installers/native/activate_local.py
uv run --offline --no-sync --no-cache python -B "$tool" --stage "$STAGE" preview
uv run --offline --no-sync --no-cache python -B "$tool" --stage "$STAGE" apply --approval "$APPROVAL"
eng_sk /eng_sk_llm status
eng_sk control 'VPN CHECK STATUS'
eng_sk inspect
```

Append `--hook-project PROJECT` to preview a project-local Codex `.codex/hooks.json`. The installer preserves an existing different hook file and stops. A compatible client must trust and load the project hook. Test the direct controls in that client before reporting interception. The hook supplies routing context for engineering prompts. The launcher controls execution of registered operations. Direct shell access can bypass those controls.

Append `--skills SOURCE_SKILLS_DIRECTORY` to preview updates for existing local copy installations. Each selected package needs a matching entry in `~/.agents/.skill-lock.json` and a `package-manifest.json` that identifies each file by SHA-256. The installer verifies the prior copy, source package and folder hash. It leaves other skills and extra files alone. It refuses to retire obsolete files. The installer reads no project databases.

Run the same apply command to complete an interrupted operation. To disable the changes in that preview, run the rollback command. The installer checks prior and desired hashes before writing. A changed target requires inspection. The host can require a reload after hook changes. The installer retains inference preferences. New users start with extra model calls off. See the [operator guide](harness.md).

```sh
uv run --offline --no-sync --no-cache python -B "$tool" --stage "$STAGE" rollback --approval "$APPROVAL"
```

## Install spaCy with uv

Run this command from the checkout to install the locked `nlp` extra in the shared environment. Keep `--inexact` to preserve other installed tools.

```sh
uv sync --locked --inexact --extra nlp
```

The extra installs spaCy 3.8.21, the English pipeline `en_core_web_md` 3.8.0 (MIT) and the French pipeline `fr_core_news_md` 3.8.0 (LGPL-LR). Both pipelines include word vectors. The first sync needs access to any packages missing from the uv cache. The skill archive excludes model files.

Check both pipelines offline without changing the environment.

```sh
uv run --offline --no-sync python -B -c 'import spacy; print(spacy.__version__, spacy.load("en_core_web_md").lang, spacy.load("fr_core_news_md").lang)'
```

The expected output is `3.8.21 en fr`. Include `--extra nlp` in later exact syncs to retain these packages.
