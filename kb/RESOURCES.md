# Offline engineering resource interface

[Engineering Skills](../README.md) › [Memory and knowledge](../DOCUMENTATION.md#memory-and-knowledge)

[Browse the engineering resource catalogue](../reference/engineering-resources.md) for readable procedures grouped by publication.

1. Run Python 3.11 or later from the installed package. The common reader opens the selected SQLite file read-only. CLI queries accept one JSON object on standard input. Every selection returns stable resource and encoding-revision IDs. The citation separately identifies the publisher's document, edition and section. Null dates mean unknown. A package snapshot is identified by its manifest and SHA-256.

2. `RESOURCE_DB` is a database file of the old schema that the caller gives. Discover resources using `uv run python -B kb/resources.py --db RESOURCE_DB discover` with `{"term":"verification","kind":"checklist","method":"keyword","subject":"verification"}`. Methods are keyword (FTS5 BM25), phrase and exact. A keyword search takes the resources with all words. When no resource has all words, it takes the resources with any subject word. `match` of each row names the step: `all words`, `any subject word`, `phrase` or `exact`. `select` takes the resources with the exact goal and scope. When none exists, it gives short rows with the match `words of goal and scope` and the outcome `UNDETERMINED`: no evaluation ran. `discover` gives the same kind of rows, without an outcome, when no resource has its goal and scope. `limit` and `offset` select the rows. Rows that hold only some words have a default of 100. Other rows have no default limit, and `limit` 0 gives each row. The MCP reply has the object `search` with the total of each step and the next call. The command line keeps the list on stdout and writes the total, the steps and the next offset to stderr. Exact accepts resource, statement, publication, edition or registered alias. Filters include goal, kind, subject, scope, source document, publisher, edition and snapshot. A protocol with checklist items is discoverable by checklist. Use history to include older resource revisions. A date never removes a row. A row with a start or an end date has the object `validity` with both dates. With `as_of`, `validity` of each row compares the ISO date with them: `VALID`, `EXPIRED`, `NOT_YET_VALID` or `NO_DATE_IN_SOURCE`. An `as_of` that is no ISO date removes no row: `missing` of `search` names it with its text, and each row shows its dates.

3. Pass `{"id":"R-FHWA-METHOD","rev":1}` to `get` for the encoded scope, indexed statement, required inputs, checks, ordered steps, checklist and branches. Pass the ID with a snapshot instead for replay. Pass `{"id":"R-FHWA-METHOD","rev":1,"scope":"intelligent transportation system requirements","facts":{"verification_method":"inspection","parent_requirement_or_need_id":"NEED-12"}}` to `evaluate`. Removing a field yields UNKNOWN with a named missing input. Distinct observations for one field can yield CONFLICT. A known different scope yields NOT_APPLICABLE. Each mapped step has its own result and next_step identifies the earliest incomplete step. Unmapped step criteria require manual review. A nonempty method name proves presence only. The reviewer judges adequacy.

4. `select` takes kind, exact goal, scope and facts. Supply a quantity as {"value":5,"unit":"mm"}. The reader converts another unit of the same dimension with the table of `kb/units.py`. Unknown units and missing values keep the selection open. A supplied fact that no criterion reads leaves the outcome and makes `information` `INCOMPLETE`. Multiple observations can be passed as an array. Calculations support a scaled product or one positive-input reciprocal with exact encoded input and output units. Independent condition checks gate computation. The reader never launches a technical provider. Review the input facts, conditions and explicit owner approval separately.

   `evaluate` and `select` give these fields beside the outcome:

   - `information` is `INCOMPLETE` when one item is missing, and `missing` and `text` name each item. The outcome does not change.
   - `validity` gives one row for the resource and one for each pinned rule, with the start, the end and the last valid day. The words are `VALID`, `EXPIRED`, `NOT_YET_VALID`, `NO_DATE_IN_QUESTION` and `NO_DATE_IN_SOURCE`, as `harness/flags.py` defines them. A date changes no outcome and no calculated value. Example: a load of 20 N against a limit of 10 N that ended in 2020 gives `FAIL` and `EXPIRED`.
   - For a dated question, `evaluate` and exact `select` report `date_applicability` for the whole proof. An expired or future rule makes the date `outside`. All records must be valid for `inside`. An undated or unreadable record leaves the date `unknown` unless another record already excludes it. A discovery hit describes only its resource. The computed result remains separate.
   - `as_of` gives the date of the question, or null. A question without a date gets no date: `text` says so and gives the dates of the resource and of each rule.
   - `withdrawn_records` names each withdrawn rule and each withdrawn source statement, with the statements that supersede it. Such a record gives no `PASS`: the outcome is `UNKNOWN`, and `result_with_withdrawn_records` keeps the computed result. A cited statement that a withdrawn statement supersedes has the same effect. `FAIL` and `CONFLICT` stay. A step of `rule_proof` has the field `result_with_withdrawn_records` when the withdrawn statement changes the result of this step: `result` is then `UNKNOWN`, and the field gives the result of the premises.
   - `text` gives the result, the information and the validity, and each missing item.
   - `missing_facts` names a field without a value. `unusable_facts` names a supplied value that the check cannot read, with its unit, the unit of the check and the reason.
   - `unmodeled_constraints` names each supplied fact that no check reads.
   - `open_steps` and `open_checklist` name the manual steps and the checklist items. No field records their result.
   - `conversions` names each converted value. A product and a reciprocal in °C or °F, and a tolerance, read a temperature as a difference: 10 K is 10 °C. An input in K is an absolute temperature. A sum in °C does not state which of the two it reads, so another temperature unit gives `UNKNOWN`.
   - `readings` of a comparison gives the outcome of each reading when the readings differ, and `spread` gives the lowest and the highest value. The outcome is then `CONFLICT`.

5. `source` takes the same pin as get. It returns the indexed paraphrase, edition, locator and original publisher URL without accessing the network. Use it when the encoded record leaves an engineering question unresolved. To generate readable files from every checklist or tool version, use `uv run python -B kb/resources.py --db RESOURCE_DB markdown NEW_DIRECTORY`.

6. Configure a local MCP client to launch `uv run python -B /path/to/package/kb/resources.py --db /path/to/common.sqlite3 mcp`. The stdio server implements MCP 2025-06-18 initialization, ping, tools/list and tools/call. After initialize send notifications/initialized. Tools discover, get, select, evaluate and source call the same read interface as the CLI. Tool results include structuredContent.result and JSON text. The server has no private store path, arbitrary filesystem arguments, HTTP listener, provider execution or writer. Consult the [MCP transport](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) and [tool message](https://modelcontextprotocol.io/specification/2025-06-18/server/tools) specifications for client framing.

7. Close writers and checkpoint any journal before distributing a database. Run `uv run python -B kb/resources.py --db DATABASE build DATABASE approved-resources.jsonl review.json`. The command writes into the one file of the knowledge base in one transaction. Another destination stops the command before the first byte, and the error names the existing file. Input rows carry one stable id, rev, kind, title, scope, goal and source statement ID. The independent review receipt must pin base_sha256 and input_sha256 and supply snapshot, parent (for subsequent snapshots), author, reviewer, reviewed_at (ISO timestamp), scope COMMON, rights_basis and true content_checked, rights_checked, dependencies_checked. The reviewer inspects every proposed field and link, source rights and privacy before signing the receipt by local attestation. A digest verifies reviewed bytes, not professional authority. No private file is an input to this import. `base_sha256` is the digest of the file before the import. The command rejects conflicting revisions and checks the integrity before the commit. A refused record, a full disk or a stopped process leaves the file as before. An earlier snapshot ID still selects its set of revisions.

8. Canonical JSON Lines and N-Triples include the versioned resource relations and snapshot memberships. Use `uv run python -B kb/catalog.py --db FRESH jsonl`, `uv run python -B kb/catalog.py --db FRESH triples` and `uv run python -B kb/catalog.py --db FRESH restore EXCHANGE.jsonl`. BM25 indexes are derived. Exports verify the seal over canonical rows and foreign keys. Check the externally retained snapshot digest before use. Unknown dates and property values stay null or absent. Named material, component, tool and tolerance specification views expose recognized reported properties. Values require their own units, issuer edition, condition, test method and value category to support a comparison.

9. For an explicitly authorized private record, `private-init NEW_PRIVATE_FILE` creates an owner-only SQLite file. `private-add PRIVATE_FILE` accepts id, rev, access_scope (PRIVATE or PROJECT), kind (note, observation, rule, decision or improvement), content and optional references [{id,rev,snapshot}]. `private-list PRIVATE_FILE` requires the selected access_scope. `private-impact PRIVATE_FILE` takes access_scope and the proposed common snapshot, compares pinned direct and linked dependencies and identifies decisions to reopen. Earlier revisions are retained. Access scope labels organize records inside an owner-controlled file; protect file access with the operating system. These operations are local commands and consume no model context or network access. Common export rejects project databases. Review candidates through verified-improvement before preparing any separately reviewed COMMON subset.

Run `python -B kb/resources.py --db RESOURCE_DB verify-provenance` to check the current resource revisions. Use `--snapshot SNAPSHOT_ID` to inspect one historical set. The read-only command reports missing source-representation URLs and missing edition-and-digest matches. Advisory findings do not change the existing source review gate.

**On this page** — [Add a reviewed source section to an issued snapshot](#add-a-reviewed-source-section-to-an-issued-snapshot) · [Compare source authority](#compare-source-authority) · [Query several knowledge bases through one MCP server](#query-several-knowledge-bases-through-one-mcp-server)

## Add a reviewed source section to an issued snapshot

Place the publisher summaries, edition and section locators in an additive source seed. Place the new protocol and checklist revisions in a separate JSON Lines file. Review both files for content, redistribution rights and common dependencies. Pin the seed digest as `source_seed_sha256` alongside the resource, parent-file and snapshot pins in the review. Run the command below on the one file of the knowledge base. A failed import leaves the file as before.

```sh
uv run python -B kb/add_depth.py kb.sqlite3 kb.sqlite3 records.jsonl source-seed.json review.json
```

## Compare source authority

Use `uv run python -B kb/compare_sources.py --db RESOURCE_DB` with an array of pinned resource IDs and record revisions. The comparison groups by stable document identity. It returns a distinct-document count and leaves independent origin unknown across multiple documents. For a reviewed interpretation, inspect a reference with a typed `agrees_with`, `differs_in_scope`, `shares_lineage` or `contradicts` link. Each link applies to its stated proposition and scope. A retrieval result or a count does not set authority or establish a new rule.

The source fallback returns the source section, historical edition and indexed paraphrase. For a separately pinned PDF or source file it also returns the matching edition representation and digest. A historical snapshot keeps the source pointer used by its resource revision. Use the source ledger to identify newer locator corrections before making a new decision.

### Replay a pinned rule

An exact discovery query can use the original rule ID. Each returned resource identifies one version. For example, pass `{"term":"bridge-dates","method":"exact"}` to `discover`, then use the returned resource ID with `get`. Its `rule_contract` lists the pinned rules with their status and their dates, their citations, and the Boolean observations a caller can supply. A null status says that the database holds no record of the rule version.

For the checkpoint bridge-date case, pass `{"id":"R-PIN-bridge-dates-v1","rev":1,"scope":"snbi_event","facts":{"start_field_date_reported_as_yyyymmdd":true,"end_field_date_reported_as_yyyymmdd":true}}` to `evaluate`. A Boolean array represents independent observations of the same fact. An absent observation remains unknown. The `unknown` and `conflict` scope values record unresolved applicability. A different scope is outside this rule.

Read `rule_proof.derivation` in dependency order. Each step identifies the original rule and version, pinned resource, evaluated premises, conclusion, source edition and section. `primitive_observations` preserves the supplied leaf observations. Only a rule can establish a derived predicate. The result leaves approval with the decision owner. CLI and MCP use the same evaluation.

Two historical ESA records use named operations on explicitly scoped observations. The availability ratio divides mean available time by total available and repair time. The inputs must have the same declared time unit and the total must be positive. The connected graph calculation uses edges minus nodes plus two. It requires nonnegative integer counts consistent with a connected graph and an explicit recorded single-component observation. A project's measured reliability and its test adequacy require separate evidence.

The scope-specific records retain the ESAC source edition, exact locator and PDF digest. For the PSS-05-04 straight-path example the printed arithmetic conflicts with the prose formula. Preserve that difference when reporting the calculated result.

The sum operation accepts distinct numeric observations in one declared unit. Each input and the output must use that same unit. A conflicting, missing, or incompatible observation prevents a numeric result.

## Prepare a PostgreSQL server

Each knowledge base is one SQLite file, and a project can [keep it in PostgreSQL](#keep-a-knowledge-base-in-postgresql). The [workspace of a team](../docs/workspace.md) uses a PostgreSQL database. The user file `~/.config/engineering-skills/postgresql.json` (or the folder `XDG_CONFIG_HOME`) gives the address in a profile.

1. Write one password file for each new role, with the mode 600. Then write the profiles. `database` of the profile `admin` is a present database of the server. The profiles `team` and `readers` name the new database and the new roles. The server refuses the name of a role that starts with `pg_`.

```json
{"version": 1, "profiles": {
  "admin": {"host": "127.0.0.1", "port": 5432, "sslmode": "disable", "database": "postgres", "user": "postgres", "password": {"file": "admin.password"}},
  "team": {"host": "127.0.0.1", "port": 5432, "sslmode": "disable", "database": "team_knowledge", "user": "team_writer", "password": {"file": "team.password"}},
  "readers": {"host": "127.0.0.1", "port": 5432, "sslmode": "disable", "database": "team_knowledge", "user": "team_reader", "password": {"file": "readers.password"}}}}
```

A relative path starts at the folder of `postgresql.json`. `sslmode` `disable` is for a server on this computer only. For another computer, leave `sslmode` out and name `sslrootcert`.

2. Read the SQL, then run it. The first command changes nothing. `--save` runs the same statements.

```sh
uv run --extra postgresql python -B kb/server_admin.py setup --profile admin --kind knowledge --writer team --reader readers
uv run --extra postgresql python -B kb/server_admin.py setup --profile admin --kind knowledge --writer team --reader readers --save
```

`setup` makes the absent roles, the database, the extensions `fuzzystrmatch` and `vector` when the server has them, the schema of the profile and the table `kb_database`. It removes the right `CONNECT` of `PUBLIC` on this database and gives it to the named roles. The role of `--writer` owns the tables and gets `CREATE` on the database. `statements` names each absent part only, so a repeated call continues an interrupted one. `password_of_profile` names the profile whose password the new role gets, and the reply shows no password. A present role keeps its password. One `setup --save` runs at a time on a server, and another call waits up to `lock_seconds` of its profile. On a present database, a role that connected with the right of `PUBLIC` only loses this right: name its profile with `--reader`. The administrator needs the rights to create roles and databases. Both extensions are optional: `extensions_not_available` names an extension that the server does not have, and `extensions_without_right` one that a superuser must install (`CREATE EXTENSION vector` in the new database).

`--kind work` makes a database for operational data (tasks, messages, queues). Give it its own database and its own roles.

A server that accepts a connection and sends no answer delays the first call by `connect_seconds` of the profile, 10 seconds by default. For `test_most_seconds` after it, 60 seconds by default, each call of the same process waits `test_first_seconds`, 1 second by default. A server that answers again serves the next call. `connect_seconds` also limits the wait for the name server. A hook of the [team workspace](../docs/workspace.md) waits at most `hook_seconds`, 1 second by default.

## Keep a knowledge base in PostgreSQL

The package gives each knowledge base as one SQLite file. The user chooses SQLite, PostgreSQL or both. In a project without `.engineering-skills/storage.json`, SQLite alone answers.


1. **Write the settings file.**

   Put `.engineering-skills/storage.json` into the project:

   ```json
   {"main": "postgresql", "read": ["postgresql"], "profile": "team"}
   ```

   `main` names the database that gets each write of `kb/database.py`: `sqlite` or `postgresql`. `read` names one or both databases for the knowledge server. `profile` names an entry of the user file `postgresql.json` ([Prepare a PostgreSQL server](#prepare-a-postgresql-server)).


2. **Copy a knowledge base into PostgreSQL.**

   ```sh
   uv run --extra postgresql python -B kb/database.py migrate --kb controlled-language
   ```

   `migrate` copies each table of the SQLite file into the schema `kb_ALIAS`. The SQLite file stays as it is. The schema also gets the views of the file and one table with the search words of each record. `warnings` names each view without a form in PostgreSQL. A second call adds the rows whose key PostgreSQL does not have. It gives an equal row its absent reason in `check_errors`. No program compares the two databases later.


3. **Write rows.**

   ```sh
   uv run --extra postgresql python -B kb/database.py write --kb ALIAS --table NAME FILE.json
   ```

   `FILE.json` has one JSON object, or a list with one object for each row. A row whose key exists stays as it is, and `kept` counts these rows. PostgreSQL takes an incomplete row, and `warnings` names each absent value. The program removes a NUL character and gives a warning. It tests the rules of the table. The first write into a copy of an earlier program version also gives this copy the present search words and views. A row that breaks a rule goes in, and its column `check_errors` names the column, the rule, the value and the reason. A SQLite file takes such a row only when its table has the column `check_errors`. `refused` names each row that the file does not take, with its key and the reason: a rule without this column, a reference to an absent record, or a value that the file permits one time. Each other load program, for example `kb/ontology.py load`, writes into the SQLite file. It gives a warning when `main` is `postgresql`.


4. **Read one database or both.**

   These tools ask each database of `read`, one after the other:

   - Search and list: `search_kbs`, `list_kbs`, `statements`, `passages`, `facts`, `meanings`, `discover`.
   - One record: `statement_source`, `passage_source`, `fact_record`, `media_record`, `discovery_record`, `get`, `source`.
   - Methods and rules: `select`, `evaluate`, `find_rules`, `impact`.

   Each row names its `database`. A record of both databases stands in the reply two times. `page_size` and `limit` count the rows of one database, and `page.total` counts the rows of both. `databases` gives the count of each database, or the reason for no result. `answer_goal`, `consult_case` and `search_autocomplete` read SQLite only, and `databases` in their replies says so.

   A search in PostgreSQL finds statements, passages, facts, resources, media records and page texts. It finds a statement also by its alias, subject, scope, limits and kind. PostgreSQL ranks the matches, so their order can differ from SQLite. The search takes the filter `language`. It uses no vectors. For another filter or the kind `rule`, `reason` in `databases` names the filter or the kind. A `source_revision` belongs to one database, and the other database gives no result for it. A `snapshot` of a reply with both databases gives the next page of both.

   With `read` set to `postgresql` alone, `eng_sk recall`, the searches of the harness and the local browser page read PostgreSQL through the same tools. With both databases, these three read SQLite, and `databases` in the reply of `eng_sk recall` says so.

   With two active databases, the start of a session and `/eng_sk_status` show `WARNING: 2 databases active. Expect duplicates. Migrate to one.`


5. **Write a SQLite file from PostgreSQL.**

   ```sh
   uv run --extra postgresql python -B kb/database.py export --kb ALIAS --to FILE
   ```

   `export` writes a new SQLite file with the tables, indexes, views and triggers of the first file. It writes over no file. When a row has a reason in `check_errors`, the file gets this column and the rules that accept a reason. `refused` names each row that the file does not take, for example two entities with one IRI (Internationalized Resource Identifier).

## Give a SQLite file the column check_errors

A knowledge base record can break a rule of its table: a value is absent, or a word stands outside the permitted list. The column `check_errors` names each broken rule of the record, and the table then takes the record. A new knowledge base file has this column in each table. A file of an earlier version gets it with one command:

```sh
uv run python -B kb/table_rules.py --db FILE add-error-column
```

The command changes the file itself, in one transaction. It writes no copy. It changes no value of a record. Before the end of the transaction, it compares the rows of each table, the result of `quick_check` and the references with the state before the change. After a failed check, the file has its earlier content.

- `changed_tables` names each table that got the column or a new rule text. A second call names no table.
- `written` is true after the change. The exit code is 0.
- `error` gives the reason when the command writes nothing. The exit code is 2.

A record without a reason still needs a correct value. The rules for JSON (JavaScript Object Notation) text stay as they are: the program leaves a damaged JSON value empty and writes its text into the reason.

The command refuses a file with the table `snapshot_export_seal`, for example `kb/engineering/engineering.sqlite3`. The seal contains a digest of the columns, and an earlier program version stops at a file with a further column.

Install the present programs before this change. An earlier program version reads the changed file. Its command `load` stops at a file whose table `kb_entity` has the rule of an even earlier version, for example `kb/controlled-language/ontology.sqlite3`, with `unsupported kb_entity kind constraint`.

## Read a result that uses a record with an error

A result can use a record with a reason in `check_errors`. The result then stays in the reply with two more keys:

- `information` has the value `INCOMPLETE`.
- `incomplete` has one entry for each broken rule. `record_table` and `record_id` name the record, `missing` names the column, and `reason` gives the cause. An entry of a proof also names its `fact_id`, or its `rule_id` and `version`. It never shows the wrong value, because this value can be private.

A result without such a record has none of the two keys. The error counts at each place of the proof: in a fact, in a rule, and in the passage that a fact or a rule names.

`find_rules` shows a rule with an error together with its `check_errors`. No program evaluates this rule. `reason` names it in `excluded_rules`, and the other rules run.

## Query several knowledge bases through one MCP server


1. **Start the stdio server.**

   From the runtime root, launch `uv run python -B kb/resources.py mcp`. A client sends `initialize`, then `notifications/initialized`, then `tools/list`. Call `list_kbs` with `{}` to read the name, schema layers and tools of each KB. Each subsequent call takes a `kb` name. Two calls can select different KBs in the same process. The reply contains the selected name and the query result in `structuredContent.result`. The text content carries the same JSON.


   The `initialize` reply holds `instructions` of at most 1200 characters. They state when to use the server, which tool to call first, that a reply gives no permission and that a missing source stays missing. They name no KB alias, so they hold for a project catalog. A disabled server gives the same text and an empty `tools/list`. The server of one resource file gives its own text, which starts with `discover` or `select`.

   `tools/list` gives `"_meta": {"anthropic/alwaysLoad": true}` on `search_kbs`, `find_rules` and `get`, and no `_meta` on the other tools. A client that reads the field loads these three tools at the start. The server of one resource file marks `get` only.

   The server loads the modules of its calls before the first request. After a change of the package files under a running server, a failed call names the changed files. Start the server again, or connect the client again. A server process that started from a package without this preload can close the connection at the first call after an update. The client then reports `Connection closed`, and a new connection corrects it.


2. **Select the database files at launch.**

   The [canonical catalog](mcp-catalog.json) defines four aliases relative to the data checkout. The `engineering` alias selects `kb/engineering/engineering.sqlite3`, which supplies both ontology and resource operations. The `ontology-engineering`, `controlled-language` and `software-engineering` aliases each select `kb/ALIAS/ontology.sqlite3`. The catalog rejects the retired name. The `list_kbs` reply names each missing or incompatible database.

   For example, the reader uses `kb/software-engineering/mini-ontology.sqlite3` only when the full file has no directory entry. Both forms of `list_kbs`, each source state of a search and each reply of a tool with `kb` include `subset` when the reader uses the smaller file. The text names the file. The benchmark and project upgrade use the same selection rule. A missing database leaves the other aliases available. An empty search then tells you only about that subset. A `mini-*` file that the reader finds in the project, a `mini-*` file of the project catalogue and a copy of the smaller file under another name also get `subset`. If the full path contains a damaged file or a broken link, the reader reports the error. Restore the full file or repair the link and restart the reader to retry.

   In an installed project the owner selects data by creating `.engineering-skills/data.json`. Setup, code upgrade, disable and rollback leave this file with the owner. Example:

   ```json
   {"data_root": "/absolute/path/to/engineering-skills-checkout", "catalog": "project-kbs.json"}
   ```

   Both keys are optional. A relative value starts at the project root. The additional catalog contains only explicitly permitted project KBs, for example `{"my-design":"data/design.sqlite3"}`. Relative database paths start at the catalog's folder. Give direct regular file paths. Each additional name must differ from the official names and the retired name.

   For Pi, the Engineering Skills source checkout includes a project registration in `.pi/mcp.json`. Start Pi from the repository root with project trust. The shared [native launcher](../installers/native/launch.py) uses the project binding when one exists. Run `pi mcp list` from that root and expect `engineering-knowledge` to show `connected`. In an open Pi session, use `/reload` and then `/mcp`. The server exposes its tools through Pi's codemode; call `list_kbs` to check which knowledge bases the server makes available. If Pi shows no registration, check project trust. If Pi lists the registration but cannot connect, check the project binding and the server error in `/mcp`. The Pi extension supplies the Engineering Skills action tools separately.

   Configure the selected project client to launch `uv run python -B /absolute/path/to/project/.engineering-skills/run.py kb/resources.py mcp` over stdio. For a single Codex CLI session, open the project and pass the command overrides below. Appending `mcp get engineering_kb --json` displays the parsed registration. Tool invocation requires a client session.

   ```sh
   codex -c 'mcp_servers.engineering_kb.command="uv"' \
     -c 'mcp_servers.engineering_kb.args=["run","python","-B","/absolute/path/to/project/.engineering-skills/run.py","kb/resources.py","mcp"]'
   ```

   Direct checkout launch uses the code checkout as the data root by default. Use `mcp --data-root CHECKOUT` to designate another checkout. The optional `--config FILE` takes precedence over the direct runtime's `MCP_CATALOG` setting in `.env`; both add project aliases only. An entry with a name of the package, for example `engineering`, stays out with a warning, and the other entries stay. An unknown field of `data.json` gives a warning too. Bound launch reads the project's `data.json`. Missing data leaves writing and routing available. Close the stdio session before replacing data or when a writer needs the read transaction to end.


3. **Query statements and ontology facts.**

   Call `statements` with `{"kb":"engineering","term":"verification","limit":10}`. Call `statement_source` with the same `kb` and the returned `statement_id` as `id`. The source row identifies the statement, scope, limits, section locator, issuer, document, edition and URL. The ontology layer also provides `facts`, `passages` and `passage_source`. For example, call `facts` with `{"kb":"engineering","term":"subClassOf","limit":10}`. An asserted fact cites its `passage_id`. Pass this ID to `passage_source` in the same KB. The passage identifies its locator within the source, section, edition and stored summary or span digest. A derived fact identifies its reasoning run. A null passage ID means the fact has no direct passage citation. The query includes stored historical facts and returns their validity dates. Statement, passage and fact searches take a literal substring, an optional `limit` from 1 to 100 (default 20), and a nonnegative `offset` (default 0). SQLite orders the results by record ID.

   Call `meanings` with `{"kb":"engineering","term":"intelligence","language":"en","as_of":"2026-01-01"}` to look up an exact written form. Choose the alias and date of the selected collection. The comparison ignores case and accents. The optional language selects matching forms and the regions of the language. Each result names one meaning, its domain, definition, lexical forms, validity dates and citation. The citation gives the source title, edition, URI and locator. Pass a non-null `passage_id` to `passage_source` for the passage. A reference can supply a citation without a passage. The tool includes historical meanings when the query omits `as_of`. It orders results by meaning ID. `limit` (default 1,000, and 0 for every meaning) and `offset` (default 0) page through the results, and `page.total` counts them. Check `list_kbs` for aliases that provide this tool.

   Follow [catalogue operation version negotiation](../docs/kb-search-interface.md#select-a-catalogue-operation-version) for exact evidence and checked continuation. Run `uv run --offline --no-sync python -B kb/vocabulary_projection.py` to emit a review manifest and the existing ontology load fields for the bundled vocabulary. Inspect the contract revision, original provenance and typed cross-collection references before authorized curation. The command writes no database. A bundled definition remains available when the main catalogue is missing or does not carry the matching revision.

   Keep the outer `query`, `kb` and `revision` of each `facts`, `passages` and `passage_source` response. These tools read SQLite directly and report `cache_identity: null`. Compare the outer revisions before combining a fact and its passage. If either revision changes, repeat both calls. A null revision leaves the comparison open. The passage record keeps its own edition `revision`, nested locator, `span_sha256` and `source_digest`. The catalog takes the source SHA-256 from the passage ingestion record or, without that digest, the edition acquisition receipt. It returns null for missing or conflicting digests.

   For a local query such as `{"sources":["engineering"],"term":"bearing","page_size":10}`, `search_kbs` returns the query and each alias's `revision` and `cache_identity`. The reader computes these tokens from file metadata, including the write-ahead log for a database, and checks for changes during the query. These tokens detect changes locally. They do not authenticate file content or name a Git commit. A cache identity applies only when the query uses the search index. A fallback or a same-file discovery search reports null for that cache.

   For the next page, repeat the query with the same filters and page size. Use the returned `page.next_offset` as `offset` and `page.snapshot` as `snapshot` on that reader. A short page or a record read gap can change the next offset. If `page.continuation` is `unavailable`, retain the earlier evidence and resolve the page or source gap. Restart at offset zero without a snapshot after a mismatch. Refresh `list_kbs` after a file replacement. The reader keeps no transaction open between calls.

   For an empty result, inspect each alias's `outcome`, `index`, `index_cause` and `reason`. A bounded fallback can miss a record. Retry the original spelling, a shorter phrase and a source-language term separately. For example, try `礎石` with `mode: "substring"`. Use `mode: "exact"` for a known fact ID. For source discovery, use `kinds: ["discovery"]` and `source_id`, then call `discovery_record` with the same alias and source ID. If the index is missing, stale or inaccessible, give the database owner the alias and diagnostic. Only the offline writer runs `kb/search_index.py build`. Repeat the original query and a known match after the owner restores the index.

   Fact results retain `passage_id` for the legacy primary passage. `direct_attestations` lists source occurrences that match reviewed edition, locator, representation digest, and RDF terms in this KB. An empty array means the reviewed source inventory supplied no direct match. `inferred_support` lists the stored proof passages of a derived fact and of an expired assertion that a rule derives again. Use [the provenance case](../tools/kb-identity/README.md#plural-evidence-lookup-using-existing-tables) for the scope of the direct verification.


4. **Query reviewed resources.**

   Select `engineering` for `discover`, `select`, `get`, `evaluate` or `source`. For example, call `discover` with `{"kb":"engineering","method":"exact","term":"R-FHWA-METHOD"}`. Give `source` the same KB name, resource ID and revision from the result. The resource reader checks the common snapshot seal before advertising these tools. The single-file command `uv run python -B kb/resources.py --db RESOURCE_DB mcp` retains the five resource tools and their existing result format.


5. **Identify an unavailable KB.**

   A duplicate name or malformed catalog stops startup. For a missing, corrupt or unsupported database, `list_kbs` reports the error beside its name. Other valid KBs continue to answer calls. The server accepts KB names and fixed tool arguments. Only the operator's launch configuration can add a file. The package manifest includes the reader and catalog. A package installation opens the designated data in place. The helper runs the requested command after checking the code binding.


6. **Add a schema adapter.**

   The [catalog reader](mcp_catalog.py) checks the statement tables, the ontology tables and their query columns, or the reviewed resource tables and seal. A new schema needs a capability check, fixed read-only queries, source attribution and a stdio test with a local fixture. Private decision stores, controlled-language edition stores with lookup grants, project inference runs and version 0.3 evidence stores use separate interfaces. JSON and JSON Lines supply configuration, records and exchanges. RDF files supply import data. The catalog exposes SQLite snapshots with the supported schema layers.


7. **Answer one goal and consult a case.**

   Call `answer_goal` and `consult_case` when `list_kbs` names them for the KB. A KB without rule tables never offers them. Both tools run the rules again and read no stored conclusion. With `as_of`, an assertion or a rule outside its validity dates is no evidence at this date. Without `as_of`, `as_of` of the reply is null and each stored record counts. `dated` then lists the used records with a start or an end date, and `note` says that the question names no date. The tools write nothing, and the owner decides.

   `answer_goal` says why one statement holds, is `contested` or does not hold: `{"kb":"software-engineering","triple":["my:outage","rdf:type","se:Incident"],"observations":[{"id":"o1","triple":["my:outage","rdf:type","se:Outage"],"origin":"log","evidence_id":"log-1"}]}`. `consult_case` takes `observations` without `triple` and returns every conclusion of the task. `unread_observations` names each observation that no active rule reads, with the reason: an empty list of conclusions says nothing about it. An observation with a missing or wrong field stays out, and the call goes on: `information` is then `INCOMPLETE`, and `missing` names the observation with the reason. A call stops when two observations have one `id`, and `consult_case` stops when no observation is usable. [The ontology guide](ONTOLOGY.md#answers-for-one-goal) defines each key.

   A page holds `limit` rows (default 1000, no upper limit) of the long lists: `why`, `why_not`, `facts` and `sources`, or `conclusions`, `questions` and `withdrawn`. `totals` counts the rows of each list. Every page holds all other keys in full, for example `status`, `claims`, `contradictions`, `checks`, `dated`, `note`, `ended`, `outside_dates` and `inactive_rules`. While `page.has_more` is true, repeat the call with `offset` from `page.next_offset` and `snapshot` from `page.snapshot`. A premise in `why` can name a fact of a later page, and a `passage_id` can name a row of `sources` of a later page. Each page runs the rules again, so a larger `limit` saves time. A `limit` of `page.total` gives every row in one page.

   `find_rules` ranks all text rules of a KB for a task: `{"kb":"software-engineering","task":"Replace the pump of cooling loop 2 without a stop of the plant."}`. It takes `kb`, `task`, `answers`, `show`, `order`, `as_of`, `limit` (default 200, no upper limit), `offset` and `snapshot`. The position is a reading order and no evidence. [The ontology guide](ONTOLOGY.md) describes the ranking.

   An error names the refused observation, date or triple. Correct it and repeat the call. After the error `restart at offset 0`, the question, the date or the database changed: repeat the first call without `offset` and `snapshot`.


8. **Name the vector model of a KB.**

   The file `kb.json` beside a database can hold the key `vectors`. A text names one definition file for each database of the folder: `{"vectors": "definition.json"}`. An object names one definition file for each database file: `{"vectors": {"bridges.sqlite3": "a.json", "roads.sqlite3": "b.json"}}`. Each path is relative to the folder of `kb.json`. A database without a name in the object uses the settings of the user. The key `further_vectors` holds a list of definition files and model names that a search with `vector_models` uses beside this model. [Search by meaning](../docs/kb-vector-search.md#a-model-for-one-knowledge-base) describes the definition file.
