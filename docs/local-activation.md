# Local engineering launcher

[Engineering Skills](../README.md) › [Setup and client controls](../DOCUMENTATION.md#setup-and-client-controls)

Use the source checkout and its existing Python environment. The local installer writes the command `~/.local/bin/eng_sk`. The command runs the [native launcher](../installers/native/launch.py) offline. An existing project binding takes precedence over checkout code. Upgrade an older binding through [project setup](../installers/multiclient/README.md) if it lacks the requested command.

Run from the checkout. Choose a new private stage path. The preview lists managed paths, previous contents and new contents by digest. Keep the stage for interruption recovery and rollback.

For project-only hook use, preview with the exact suffix `--hook-project "$PROJECT" --session-hook-project "$PROJECT" --project-only`. Activation approval and runtime approval are separate. Check the prior hook state before activation and the baseline binding before runtime upgrade. If verification fails, roll back hook activation first with the activation stage and approval. Verify the prior hook state while the candidate runtime remains active. Then run `project_upgrade.py rollback --stage-dir "$UPGRADE_STAGE" --approval "$UPGRADE_PLAN_ID"` and verify the baseline binding. A direct handler call verifies handler behavior only. Native hook delivery needs a separate delivery check.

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

After `uv sync`, the local model installer checks whether its current Python interpreter can find each previously missing library. If a library still lacks an import path, the error names the library, interpreter and checkout. Check that the launcher uses the environment for that checkout before retrying.

Check both pipelines offline without changing the environment.

```sh
uv run --offline --no-sync python -B -c 'import spacy; print(spacy.__version__, spacy.load("en_core_web_md").lang, spacy.load("fr_core_news_md").lang)'
```

The expected output is `3.8.21 en fr`. Include `--extra nlp` in later exact syncs to retain these packages.

### Turn the options on and off

The request classifier defaults ON and vector search defaults OFF when `local-models.json` is absent. Each setting works for the user of the computer, in every project. An explicit `classifier: false` keeps the classifier off. An unreadable or invalid settings file disables both local models. When spaCy is absent, the enabled classifier returns no suggestion and word rules continue; `eng_sk /eng_sk_classifier on` installs spaCy.

```sh
eng_sk /eng_sk_classifier on
eng_sk /eng_sk_classifier off
eng_sk /eng_sk_vectors on
eng_sk /eng_sk_vectors off
```

`eng_sk /eng_sk_classifier on` installs spaCy when it is absent. The first activation trains a small text classifier from `kb/request-examples.jsonl` with a fixed seed, in about 30 seconds, and keeps it in `~/.cache/engineering-skills/models/`. The prompt hook then asks the classifier for the question type or the discipline when the word rules find none. The word rules decide first. An answer needs a probability of 0.5 or more.

`eng_sk /eng_sk_vectors on` turns the search by meaning on. `docs/kb-vector-search.md` describes it.

### One process for each option keeps the models

`kb/model_worker.py` holds the models of one option in one process of the user. The Unix sockets lie in `~/.cache/engineering-skills/worker/`, in a folder that only the user can read, and each socket has its own `.lock` file:

- `vectors-2-<12 characters>.sock`: the vector search. `2` is the number of the protocol, and the characters come from the versions of Python and of the libraries. Projects with equal versions share this process, also when their package versions differ, so a model stands in memory once.
- `classifier-2-<12 characters>.sock`: the classifier. The characters also come from the program and the examples of the classifier, so two classifiers never answer for each other.

The knowledge server starts a process when its option is ON. A model loads once. A failed load gets another attempt after 30 seconds. A process ends after 8 hours without a request, after `off` for its option, when the code of its own package copy changes, and when its package copy or its interpreter is absent. `scripts/run_tests.py` ends the processes of a test module after the module, and gives them an idle time of 60 seconds.

Versions up to 0.5.41 use the socket `models.sock`. A server that started before an update of its code gets no vectors after the update, and the search names the reason. Start its session again.

A prompt hook waits at most 0.25 seconds and a search waits at most 1 second for each model of a source while the model or its vectors load, and at most 3 seconds for the comparison of loaded vectors; without an answer in time, the word rules and the word search give the result.

`eng_sk /eng_sk_vectors status` shows the settings, the loaded parts with their load times, and failed loads. `process` is the vector process, and `processes` lists the process of each socket.
