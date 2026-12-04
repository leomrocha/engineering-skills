# Existing skill dependency inventory

Full machine-readable path/import/reference/command inventory: `preimplementation-skill-inventory.json`. Inventory was captured from the extracted 0.5.23 package before the portability edits.

| Existing skill | Bundled scripts and imports | Installed references and runtime | Optional providers / notices |
|---|---|---|---|
| `engineering-discussion` | Markdown only | Local Markdown references. Router and KB calls use the project binding helper. | Its practice reference mentions LAMMPS and OpenSees for case provenance; no provider is installed or invoked. Package MIT license; source citations retain their own terms. |
| `engineering-format` | `render.py`; Python standard library (`argparse`, `json`, `pathlib`, `string`) | Relative templates/examples; script runs by project path. | No provider. Package MIT license. |
| `engineering-writing` | Text only | No script, Python, or SQLite dependency. | No provider. Package MIT license. |
| `feature-tolerances` | `scripts/assess.py`; Python standard library (`argparse`, `json`, `sys`, `decimal`, `pathlib`) | Self-contained skill-relative script. | No provider. Package MIT license. |
| `knowledge-curation` | No bundled script | Uses the pinned Python runtime and common SQLite for source acquisition and KB rebuild. | SQLite is runtime storage; no external provider. Package MIT license. |
| `knowledge-search` | `c4_review.py`; Python standard library plus local `resources` and `resource_store` modules from the bound runtime | Uses scripts, resource APIs, files and SQLite in the pinned runtime. The installed review script now runs through the project helper. | Optional local MCP interface; no network required for offline search. Package MIT license. |
| `verified-improvement` | `check.py`, `logbook.py`; Python standard library; Linux `fcntl` for local log locking | Script paths are explicitly project/skill-root scoped; the reviewer extracts and runs the package under test in a disposable directory. | Logbook may require a configured reader tokenizer only for that selected operation; does not itself call an inference provider. Package MIT license. |

No per-skill LICENSE/NOTICE files were present in the 0.5.23 source. The repository-level `LICENSE` is MIT. `SOURCE-REGISTER.md` and citation records govern third-party material; the package does not relicense those sources. The skills CLI copies the selected directories into `.agents/skills`; it does not install their system dependencies.
