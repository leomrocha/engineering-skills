# Project source extraction and coherence

The project inventory reads the tracked files and individually named private source files that the owner scope permits. It retains a source pin and selected declarations from each supported file. It keeps original text at the owning file. The source reader checks the path, revision and digest before returning any bytes. A file with incomplete extraction remains available through that same reader when policy permits.

Admission covers every eligible path in the owner selection. An unsupported format or a parser failure has an explicit reason while the original remains directly readable. The source size alone excludes no file. Use the `next` arguments from `project-inventory` in source mode to read consecutive bytes under the same exact source pin. A changed source or withdrawn access stops that continuation. A coverage reply names the visible population, its extraction gaps and its separately unobserved runtime evidence.

```mermaid
flowchart LR
    A["Permitted project source"] --> B["Native extraction"]
    B --> C["Inventory snapshot"]
    C --> D["Scoped coherence and navigation"]
    A --> G["Check current source and target bytes"]
    G --> D
    D --> E["Exact source and fragment expansion"]
    F["Observed runtime receipt"] --> D
```

The parser and evidence class describe the check that ran.

| Input | Structures read | Coverage limits |
|---|---|---|
| Markdown and skill pages | MarkdownIt headings, local links, front matter locations and fenced examples. The YAML reader supplies selected front matter fields. | Examples retain their language and location. The reader does not interpret code as an instruction or observation. |
| Python | Python AST definitions, imports and lexically resolved calls through explicit module receivers. The reader converts AST offsets to the original source encoding. | A local binding, changed receiver, ambiguous module, unknown member or unavailable source can leave a call unresolved. The reader records native and structured status separately. Static calls establish no runtime execution. |
| JavaScript and TypeScript | Tree-sitter declarations and relative imports. | Package and dynamic call resolution require separate evidence. |
| Bash and SQL | Tree-sitter Bash commands, literal heredoc spans and generic SQL statements. | The reader does not run shell or SQL. Dialect semantics and runtime behavior require separate evidence. |
| JSON Lines, CSV and TSV | Streamed UTF-8 records, exact source spans, row counts and structural checks. | The graph keeps counts and a source link. It retains no field values. Invalid input reports an explicit gap. |
| JSON, YAML and TOML | Selected declarations, manifest paths and source pointers. The `uv.lock` reader records the bounded TOML header. Duplicate field names produce an extraction gap. | The reader does not interpret arbitrary configuration values or infer installed dependencies. |

A caller without a parser receives a scope-limited fallback or an explicit extraction gap. A Python syntax result can remain available while structured extraction reports a gap. The source record then reports partial coverage. Markdown falls back to outer fences and ATX headings. The reader records source locations using one-based line numbers and zero-based, end-exclusive byte offsets. A structured declaration may cite the containing record and its JSON pointer. A Markdown inline link cites its containing source block. Use the owner’s source reader to inspect the exact text at that location.

The inventory’s owner-private census records a Git tree revision and the separate index. It gives each visible census location its scope decision, source role, possible parser family, responsible project role and condition for another check. Explicit exclusions, absent includes, missing exact grants for private files, conflicted index entries, removed index entries and partial or unsupported extraction have separate reasons. A binary-format suffix records a possible format. Git tree byte size and bounded source readback supply separate evidence. A parser family identifies possible dispatch. It supplies no extraction result until an admitted read runs. Protected locations retain only masked identities. The ordinary coverage response supplies counts for sources visible under current owner policy.

## Verify documentation references

Run `eng_sk project-inventory --mode coherence --path DOCUMENT` to check the visible links of a document. The `eng_sk_project_inventory` MCP action accepts the same mode and path. Follow the returned continuation for more links. The reader checks the saved source revisions against the currently readable files before it returns an expansion.

A verified documentation link requires current bytes at both endpoints and one matching target section when the link names a fragment. A revision mismatch gives a stale-reference finding. An ambiguous fragment or unavailable target leaves the check unknown. The private inventory retains masked identities and originating locations for links outside owner scope. Ordinary readers omit those links and counts. An installed or generated file alone cannot establish that a host consumed a hook result. Record host acknowledgments and runtime observations separately. A verified negative requires complete evidence coverage for the requested scope and observation window.

Use the complete `source_lookup.arguments` from a saved inventory record. Its `expected_revision` and `expected_digest` pin the source independently of the current selection. The reader refuses the saved lookup after a source revision changes. Use `eng_sk project-inventory --mode source --path DOCUMENT` when you want the current selected source and its bytes.

## Trace a declared command

Run `eng_sk project-inventory --mode coherence --command plan` or pass `mode: coherence` and `command: plan` to the action MCP tool. The current `plan` contract identifies its skill, code file, test file and instruction section. The reader opens each exact allowed target independently. A missing, changed or revoked target leaves that relationship unverified. Other current links remain available. These links establish declared file relationships. The runtime receipts own any observed command run, test result or host use.

## Resolve skill scripts

The skill checker resolves `SKILL_DIR` under the exact direct skill file given to the checker. A command in Knowledge Search resolves against that skill’s scripts. Use a project-relative `skills/NAME/…` path to identify another skill explicitly. The checker reports an owner gap when it cannot identify the declaring skill.

The package generator ignores headings inside code fences and pins each route section to its original byte bounds and digest. A metadata-only preamble remains separate from the prose passage index.


### Check recognized SQLite syntax without execution

The SQL reader uses the generic syntax tree and recognizes selected SQLite forms at their original byte ranges. These forms include syntactic PRAGMA assignments and calls, distinct `WITHOUT ROWID` and `STRICT` table options, and a `key` column in a file with a recognized SQLite form when the equivalent quoted declaration parses. A quoted example, unattached table option, duplicate option or ambiguous dialect keeps its own syntax disposition. The reader retains the original bytes and records a separate gap for runtime behavior and dialect semantics.
