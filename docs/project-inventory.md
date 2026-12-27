# Project source extraction and coherence

The project inventory reads the tracked files and individually named private source files that the owner scope permits. It retains a source pin and selected declarations from each supported file. It keeps original text at the owning file. The source reader checks the path, revision and digest before returning any bytes. A file with incomplete extraction remains available through that same reader when policy permits.

```mermaid
flowchart LR
    A["Permitted project source"] --> B["Native extraction"]
    B --> C["Inventory snapshot"]
    C --> D["Scoped coherence and navigation"]
    D --> E["Authorized source expansion"]
    F["Observed runtime receipt"] --> D
```

The parser and evidence class describe the check that ran.

| Input | Structures read | Coverage limits |
|---|---|---|
| Markdown and skill pages | MarkdownIt headings, local links, front matter locations and fenced examples. The YAML reader supplies selected front matter fields. | Examples retain their language and location. The reader does not interpret code as an instruction or observation. |
| Python | Python AST definitions and explicit import declarations. The reader honors the source encoding declaration and checks byte offsets against the original file. | The inventory records native and structured extraction status separately. Call resolution and runtime effects require separate evidence. |
| JavaScript and TypeScript | Tree-sitter declarations and relative imports. | Package and dynamic call resolution require separate evidence. |
| Bash and SQL | Tree-sitter Bash commands, literal heredoc spans and generic SQL statements. | The reader does not run shell or SQL. Dialect semantics and runtime behavior require separate evidence. |
| JSON, YAML and TOML | Selected declarations, manifest paths and source pointers. Duplicate field names produce an extraction gap. | The reader does not interpret arbitrary configuration values. |

A caller without a parser receives a scope-limited fallback or an explicit extraction gap. A Python syntax result can remain available while structured extraction reports a gap. The source record then reports partial coverage. Markdown falls back to outer fences and ATX headings. The reader records source locations using one-based line numbers and zero-based, end-exclusive byte offsets. A structured declaration may cite the containing record and its JSON pointer. A Markdown inline link cites its containing source block. Use the owner’s source reader to inspect the exact text at that location.

The inventory’s owner-private census records a Git tree revision and the separate index. It gives each visible census location its scope decision, source role, possible parser family, responsible project role and condition for another check. Explicit exclusions, absent includes, missing exact grants for private files, conflicted index entries, removed index entries and partial or unsupported extraction have separate reasons. A binary-format suffix records a possible format. Git tree byte size and bounded source readback supply separate evidence. A parser family identifies possible dispatch. It supplies no extraction result until an admitted read runs. Protected locations retain only masked identities. The ordinary coverage response supplies counts for sources visible under current owner policy.

## Verify documentation references

Run `eng_sk project-inventory --mode coherence --path DOCUMENT` to check the visible links of a document. The `eng_sk_project_inventory` MCP action accepts the same mode and path. Follow the returned continuation for more links. The reader checks the saved source revisions against the currently readable files before it returns an expansion.

A documentation link can establish navigation to a current source and section. A revision mismatch gives a stale-reference finding. An omitted or unavailable target leaves the check unknown. Invoke the referenced source reader only with current access. An installed or generated file alone cannot establish that a host consumed a hook result. Record host acknowledgments and runtime observations separately. A verified negative requires complete evidence coverage for the requested scope and observation window.

## Resolve skill scripts

The skill checker resolves `SKILL_DIR` under the exact direct skill file given to the checker. A command in Knowledge Search resolves against that skill’s scripts. Use a project-relative `skills/NAME/…` path to identify another skill explicitly. The checker reports an owner gap when it cannot identify the declaring skill.

The package generator ignores headings inside code fences and pins each route section to its original byte bounds and digest. A metadata-only preamble remains separate from the prose passage index.
