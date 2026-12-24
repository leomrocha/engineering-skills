# Local engineering launcher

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

## Optional local language models

The optional extra `nlp` installs spaCy and two pipelines with word vectors: `en_core_web_md` for English and `fr_core_news_md` for French. The extra pins each version and `uv.lock` pins each digest. The models run without a network. The French model has the license LGPL-LR. The package does not contain the model files.

```sh
uv sync --inexact --extra nlp
```

Load a model by its name, for example `spacy.load("en_core_web_md")`. The import of spaCy takes some seconds, so keep one process open for repeated calls.

### Turn the options on and off

Two options are OFF until the operator turns them on. Each command works for the user of the computer, in every project.

```sh
eng_sk /eng_sk_classifier on
eng_sk /eng_sk_classifier off
eng_sk /eng_sk_vectors on
eng_sk /eng_sk_vectors off
```

`eng_sk /eng_sk_classifier on` installs spaCy when it is absent. The first activation trains a small text classifier from `kb/request-examples.jsonl` with a fixed seed, in about 30 seconds, and keeps it in `~/.cache/engineering-skills/models/`. The prompt hook then asks the classifier for the question type or the discipline when the word rules find none. The word rules decide first. An answer needs a probability of 0.5 or more.

`eng_sk /eng_sk_vectors on` turns the search by meaning on. `docs/kb-vector-search.md` describes it.

### One process keeps the models

`kb/model_worker.py` holds the models of both options in one process of the user. Its Unix socket lies in `~/.cache/engineering-skills/worker/`, in a folder that only the user can read. The knowledge server starts the process when an option is ON. A model loads once. The process ends after 8 hours without a request, after `off`, and when the code changes. A prompt hook waits at most 0.25 seconds and a search waits at most 1 second for each source; without an answer in time, the word rules and the word search give the result.

`eng_sk /eng_sk_vectors status` shows the settings, the loaded parts with their load times, and failed loads.
