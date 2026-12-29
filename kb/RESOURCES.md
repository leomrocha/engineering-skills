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

## Choose the storage of a project

A project reads its collections from SQLite files. A project without `.engineering-skills/storage.json` keeps this behavior: the server loads no driver and opens no connection. The file gives a collection another storage:

```json
{"version": 1,
 "collections": {"software-engineering": {"route": "postgresql-or-offline-copy", "profile": "team", "offline_copy": "copies/software.sqlite3"}}}
```


1. **Select the route.**

   `sqlite` reads the complete file, or the sample file `mini-*` when the complete file is absent. `postgresql` reads the server, and no file answers in its place. `postgresql-or-offline-copy` reads the offline copy during an outage of the server only.

   `parallel` keeps the complete file and a server collection beside it: each write goes into both stores, and each tool reads both. Point 16 describes it.

   `file` belongs to the routes `sqlite` and `parallel`: this file answers in the place of the file of the catalogue. The value is an absolute path or a path in the project.

   `profile` names the server settings. `collection` gives the ID on the server; the default is the alias. `default` holds one entry for the canonical aliases and the aliases of the project catalogue. An entry of `collections` stands above it. `all_from` lists profiles, and each collection that the profile can read becomes an alias. A full stop replaces each character that an alias cannot hold: `team/units` gives `team.units`.

   `permitted_age_hours` of an entry gives the age that an offline copy can have, in hours. The default is 168. An object gives one number for each use: `{"search": 24, "record": 168, "reasoning": 8}`. An older copy answers too, and its reply names it `older`. `--permitted-age-hours` of `set` takes one number.

   The commands show, test and change the choice. `show` opens no connection. `set` and `unset` write with `--save` only.

   ```sh
   uv run python -B kb/resources.py storage show
   uv run python -B kb/resources.py storage check --kb software-engineering
   uv run python -B kb/resources.py storage set --kb software-engineering --route postgresql --profile team
   ```


2. **Write the profile of the user.**

   The file `~/.config/engineering-skills/postgresql.json` (or the folder `XDG_CONFIG_HOME`) holds the address. The project file never holds it.

   ```json
   {"version": 1, "profiles": {"team": {"host": "db.example", "database": "knowledge", "user": "reader",
     "sslrootcert": "/absolute/path/ca.pem", "password": {"file": "/absolute/path/password"}}}}
   ```

   `password` names a file or a variable (`{"env": "NAME"}`). The password file needs the mode 600. Defaults: `port` 5432, `schema` `engineering_skills`, `sslmode` `verify-full`, `connect_seconds` 10, `statement_seconds` 30, `rest_seconds` 20. `lock_seconds` 1200 limits the wait of a command for another writer of the collection, and for another program that locks its SQLite file. The value 0 sets no limit. `repeat_seconds` 0.4 is the time between the first and the third test of an address without an answer in one call, and 0 gives one test. `test_first_seconds` 1 and `test_most_seconds` 60 give the waits between two tests of a server without an answer. With `test_first_seconds` 0 each call tests the server.

   `rest_seconds` gives the time that a search can use after its `time_limit`: the first half for further matches, the rest for their order and their records. The value 0 sets no limit, and the search then reads until it fills the page. In a search of several sources with a time limit, a source uses less: a part of the time that no source has, or a third of its own time.

   `connect_seconds` limits the address test and the login, about this time together. The server stops a statement after `statement_seconds`, or earlier at the time limit of a search. The client waits `connect_seconds` longer (10 when the value is 0). Then it ends the line, and the cause is `outage`. In a search with a time limit, the client waits one half of the time of this source longer, and `connect_seconds` at most. With `statement_seconds` 0 the client waits without a limit on a line that stays open.

   `sslmode` `disable`, `allow` and `prefer` are valid for a socket path and a loopback address only. The variables `PG*` of the environment have no effect.

   The Python environment of the server needs the package `psycopg[binary]>=3.3,<4`. In the folder of the MCP registration, `uv sync --locked --inexact --extra postgresql` installs it and keeps the other packages. Without it, a collection on a server gives the cause `driver`, and each collection in a file answers.


3. **Read the copy of a reply.**

   With a storage file, each source row and each reply of a tool with `kb` holds `copy`: `name` (`complete_file`, `sample_file`, `postgresql`, `offline_copy` or null), `collection`, `revision`, `reason` and `cause`. A null `name` means that no copy answered. `list_kbs` and the storage commands add `passed_over`, the copies that did not answer.

   Causes: `absent`, `sample`, `receipt`, `outage`, `driver`, `profile`, `authentication`, `certificate`, `permission`, `schema`, `server`, `writer`, `identity`, `revision`, `operation` and `release`. `outage` permits an offline copy. `identity` (another server or database answers) and `revision` (the server holds an earlier revision than the last known one or than the offline copy) permit it too. After a refused login or a denied access, no offline copy answers until the server accepts this identity again. The answer to a command of `kb/collection_load.py` counts as the answer to a read. An identity that can read and has no right to write or to keep a copy keeps its offline copy. An identity without the right to read the table `kb_search_text` uses the exact tools of the server, and no offline copy answers it. `permission` has one text for an absent collection and for a collection without a right.

   A change of the file has effect at the next call. A page snapshot of the earlier choice is refused. A call that finds no answer tries the profile once, and the other collections of this profile get the same cause. The time to the next test grows from `test_first_seconds` to `test_most_seconds`, with a random part. `storage check` tests at once. After a statement without an answer, the call also tests the address, for `connect_seconds` at most. In a search with a time limit, this test has one half of the time of the source at most, so the other sources keep their time.

   A line that ends during a call starts the call again, at one revision of one copy. After a second lost line the offline copy gives the complete reply. A page snapshot of another copy is refused, so one list never joins two copies.

   With the name `offline_copy`, `copy` also holds `refreshed_at`, `age_hours`, `use`, `permitted_age_hours`, `age_state` (`within`, `older` or `unknown`), `verified`, `absent_operations`, `last_server_revision`, `pending_writes` and `outage` with its start, the count of failures and the time of the next test.


4. **Give an offline copy its receipt.**

   The receipt `FILE.copy.json` stands beside the file. `bytes` equals the file size, and `collection` equals the ID on the server. A sample file is never an offline copy, with or without a receipt.

   ```json
   {"format": "engineering-skills-offline-copy", "version": 1, "collection": "software-engineering", "revision": "r1",
    "refreshed_at": "2026-01-02T03:04:05+00:00", "coverage": "complete", "bytes": 1048576}
   ```

   `kb/collection_load.py` writes this receipt for the file of a `switch`, of an `export` and of a `refresh`, with `sha256`. A reader compares the content with this digest: a changed file does not answer, and the cause is `receipt`. A receipt without `sha256` gets a test of the size, and `verified` names the test. During a refresh the receipt holds `write_mark`: the change counter and the application ID of the SQLite header after the write. The key `earlier` describes the content before the write.

   The receipt of an export also holds `scope` (tables and refused records), `operations` (supported and absent) and `contents`. `earlier` describes the file before a replacement that did not end.


5. **Prepare the server.**

   This procedure starts with an empty PostgreSQL 19 server, for example a container on this computer, and ends with the first shared search. It needs the address of the server, the name of an administrator role, and a file with the password of this role.

   a. Write one password file for each new role, with the mode 600. Then write the profiles. `database` of the profile `admin` is a present database of the server. The profiles `team` and `readers` name the new database and the new roles. The server refuses the name of a role that starts with `pg_`.

   ```json
   {"version": 1, "profiles": {
     "admin": {"host": "127.0.0.1", "port": 5432, "sslmode": "disable", "database": "postgres", "user": "postgres", "password": {"file": "admin.password"}},
     "team": {"host": "127.0.0.1", "port": 5432, "sslmode": "disable", "database": "team_knowledge", "user": "team_writer", "password": {"file": "team.password"}},
     "readers": {"host": "127.0.0.1", "port": 5432, "sslmode": "disable", "database": "team_knowledge", "user": "team_reader", "password": {"file": "readers.password"}}}}
   ```

   A relative path starts at the folder of `postgresql.json`. `sslmode` `disable` is for a server on this computer only. For another computer, leave `sslmode` out and name `sslrootcert`.

   b. Read the SQL, then run it. The first command changes nothing. `--save` runs the same statements.

   ```sh
   uv run --extra postgresql python -B kb/server_admin.py setup --profile admin --kind knowledge --writer team --reader readers
   uv run --extra postgresql python -B kb/server_admin.py setup --profile admin --kind knowledge --writer team --reader readers --save
   ```

   `setup` makes the absent roles, the database, the extensions `fuzzystrmatch` and `vector` when the server has them, the schema of the profile and the table `kb_database`. It removes the right `CONNECT` of `PUBLIC` on this database and gives it to the named roles. The role of `--writer` owns the tables and gets `CREATE` on the database. `statements` names each absent part only, so a repeated call continues an interrupted one. `password_of_profile` names the profile whose password the new role gets, and the reply shows no password. A present role keeps its password. One `setup --save` runs at a time on a server, and another call waits up to `lock_seconds` of its profile. On a present database, a role that connected with the right of `PUBLIC` only loses this right: name its profile with `--reader`. The administrator needs the rights to create roles and databases. Both extensions are optional: `extensions_not_available` names an extension that the server does not have, and `extensions_without_right` one that a superuser must install (`CREATE EXTENSION vector` in the new database).

   `--kind work` makes a database for operational data (tasks, messages, queues). Give it its own database and its own roles. A command of a collection refuses a work database.

   c. Load a knowledge base, and give the reader its right. `--grant` takes the name of the role.

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py switch --kb software-engineering --profile team --to postgresql --grant team_reader --save
   ```

   d. Check the server, select the collection in the project of a reader, and search.

   ```sh
   uv run --extra postgresql python -B kb/resources.py storage check --profile readers
   uv run --extra postgresql python -B kb/resources.py storage set --kb software-engineering --route postgresql --profile readers --save
   uv run --extra postgresql python -B scripts/eng_sk.py recall "limit of open connections" --source knowledge
   ```

   `storage check` gives `servers`, one entry for each profile of the checked aliases. `--profile NAME` checks one profile without a route.

   - `database`: `kind`, `version`, the version that this program knows, the size and the time of the last backup. A null `version` means that a program without this table made the database. The next command that makes a table of a collection writes it.
   - `collections`: the revision, the size, the version of the layer, and the profiles that can read and write. `others` counts the roles without a profile. `layer_version` is null for a role without the right to read it. The list holds the collections that this role can see.
   - `extensions`: the installed and the available version. `connections`: the open lines and the lowest limit that holds for this role. `rights` holds the rights of this role. `roles` holds the profiles that can connect, and `public_connect` is true when each role of the server can connect.
   - No text names a role: a profile stands for its role. A fault gives `cause` and `reason`.

   A changed password needs no new start: each new connection reads the password file. PostgreSQL asks for the password at the start of a connection only, so the kept connection of a process answers after the change until it ends. The statement `SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename='ROLE'` of an administrator ends the connections of a role. A right that a role loses holds from the next statement.

   e. Change the rights later. Without `--save` the command shows the counts only.

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py rights --kb software-engineering --profile team --grant team_reader --grant-write team_agent --save
   uv run --extra postgresql python -B kb/collection_load.py rights --kb software-engineering --profile team --revoke team_agent --save
   ```

   `--grant` gives the right to read, `--grant-offline` adds the rights for an offline copy, and `--grant-write` adds the right to change records with `load`, `withdraw`, `correct-literal` and `sources`. The owner of the tables alone changes tables, gives rights and publishes. `--revoke` removes each right of a role on the collection, also on its retired copies, before the command gives the new rights. So `--revoke ROLE --grant ROLE` leaves the right to read. `still_reading` counts the roles of `--revoke` that still read the collection through `PUBLIC` or through another role. The right to connect stays: `REVOKE CONNECT` on the database removes it.

   A role with the right to write changes the column `revision` of its own collections in `kb_collection`, and no other entry: the first `--grant-write` gives this list a row rule. The server refuses the write of a record text by a role with a row rule on the table of the record. A role that is not the owner of the tables gets the cause `permission` from `rights`, and no right changes.

   The tables of a collection:

   `kb/collection_load.py` loads the server. Another program can load it with the same tables. The schema of the profile holds `kb_collection(collection_id text PRIMARY KEY, schema_name text NOT NULL, revision text NOT NULL, title text)`. One schema holds one collection, with the tables `source_document`, `document_edition`, `document_section`, `source_statement`, `src_source_passage`, `kb_fact` and `term_alias` of the SQLite form. The table `kb_search_text(kind, id, field, text)` holds the normalized text of each searchable column, with the texts of the word index of a file. Without it exact reads work and a search is `incomplete`. With these four columns only, a search gives the complete result, and each call builds its word index in temporary tables. The next `load` of `kb/collection_load.py` gives such a collection the stored word index below.

   - `statement`: the fields `statement_id`, `statement_text`, `statement_kind`, `scope`, `limits`, `alias` (each label of `term_alias`) and `subject` (each name of its subjects).
   - `passage`: the fields `passage_id`, `summary` and `locator`. A search also reads `statement_id`, `alias` and `subject` of its statement.
   - `fact`: the fields `fact_id`, `subject`, `predicate`, `object`, `alias` (each written form of its entities) and `annotations` (the public values, in the order of their names).
   - `resource`: the fields `resource_id`, `title`, `goal`, `scope`, `kind`, `detail` (each value of `resource_detail`), `statement.statement_text`, `statement.alias` and `statement.subject`. The column `revision` holds the revision of the resource, and 0 for each other kind.
   - `media`: the fields `media_reference_id`, `title`, `provider`, `record_id`, `canonical_uri`, `media_uri`, `source_page_uri`, `creator`, `license_name`, `license_uri`, `attribution`, `locator_json`, `metadata_json` and `segment` (the texts of `media_segment`).

   `kb/collection_load.py` stores the word index beside the texts:

   - `kb_search_text` has the further columns `origin` (the row that gave the text, for example an alias), `place`, `text_id`, `words` (`tsvector` with a GIN index) and `tokens` (the count of the words).
   - `kb_word(word, record, text_id, weight)` holds each word of each text. `kb_word_record`, `kb_word_size`, `kb_vocabulary` and `kb_word_total` hold the record numbers, the sizes, the count of records of each word and the totals.
   - `kb_rule_text(kind, id, version, origin, place, titled, pairs, words)` holds one row for each text of each rule: its words and its pairs of adjacent words as 64-bit numbers. `kb_rule_pair(pair, text_id)` holds the same pairs by number. The server compares the found records with them and sends the rules of the reply only. The program that writes the records changes these rows in the same transaction. A rule that plain SQL writes is absent from the related rules until `kb/collection_load.py` writes this rule.
   - Triggers on `kb_search_text` change these tables in the transaction of the texts, also for a write in plain SQL.
   - `kb_page_word(word, record, weight, places)` holds each word of each page of `discovery_record` with its places, and `kb_page(record, size, letters)` holds the count of its words and its character pairs. They serve the pages as `discovery_fts` serves them in a file. The rows with a negative number hold the words of the resources, as `resource_fts` of a file. Triggers on `discovery_record`, `resource_revision`, `resource_detail` and `source_statement` change them, also for a write in plain SQL. A role with a row rule or without a right on one of these tables reads no row with a negative number, because such a row can hold words of a hidden detail. `discover` then computes the words from the rows that the role can read. The next write to a collection of an earlier program, or `kb/collection_load.py vectors --save`, gives the collection these triggers and this row rule.

   The server ranks the matches with BM25, the formula of the word index of a file. It takes the words from `kb_word`. The column `words` serves the SQL of other programs. The server cannot report an absent row of `kb_search_text`: a search then misses the record when no other text holds a word of the request. A writer changes `revision` in the transaction of its change.

   A reader role needs `SELECT` on `kb_collection`, and `USAGE` and `SELECT` on the schema of each collection. A writer role needs `CREATE` on the database, and it owns the schema of the profile with its tables. A call sends the words of its search to this server.

   Row rules of the server (row-level security) hide single records. A hidden record gives no match, count, suggestion or rank. A row of a link table and a proof step that point to it are absent, and the proof of a derived fact then holds `incomplete` without the ID. A stored column of a visible record stays as it is, for example `passage_id` of a fact. The key `links` of a search then names this ID with the outcome `unavailable` and the reason `unknown source ID`, and gives no content of the hidden record. Hide the visible record to hide the column. The reply names the freshness of a derived fact `unknown` for such a role.

   `kb/collection_load.py` also writes row rules on the word index and on the vectors. A role reads the texts, words, parts and vectors of its visible records only. A text from an alias, a subject or a written form needs the right to read its row too. The function `kb_open()` is true for a role that no row rule and no absent right limits. Such a role reads the stored counts. The server counts the visible words of another role in each search: with 110,000 records, words that 25 to 100 % of the records hold needed 2.1 to 6.4 s, and a word of one record 1 s. A role without a row rule needed 1.6 to 5.7 s and 0.2 s. These are times of one computer. While other programs used its processors, the searches of the role with the row rule needed up to 13.7 s, and some of them ended at the default limit as incomplete.

   A reader role needs the right `TEMP` on the database for `consult_case`, `answer_goal` and a collection without the stored word index. `PUBLIC` has this right in a new database. Two extensions are optional: `fuzzystrmatch` makes the correction of a word faster, and `vector` permits the search by meaning.


6. **Check the limits.**

   A server collection gives `statements`, `statement_source`, `passages`, `passage_source`, `facts`, `fact_record`, `meanings`, `impact`, `find_rules`, `answer_goal`, `consult_case`, `search_kbs`, `search_autocomplete`, `discover`, `select`, `get`, `evaluate`, `source`, `media_record` and `discovery_record`, with the replies of its file. A tool needs its tables: a collection without rules gives no `find_rules`. The tools of private notes keep the local private file. A collection of an earlier program holds no words of pages, resources and media records. The next `load` or `vectors --save` of `kb/collection_load.py` writes them. Until then the seven tools refuse, and a search names these kinds in `kinds_not_supported`.

   The server searches, ranks and reads the records. The knowledge server keeps no table of the collection. It keeps the replies and the order of the last searches for the next page. A search receives the number, the ID and the score of each match, and the complete records of its page only. For the related rules the process keeps counts of the rules and no text of a rule. A new revision or another right frees the kept values. Between two reads of one call the records keep one state.

   A search that reaches `time_limit` on a server collection continues for up to `rest_seconds` of the profile. It asks for the complete result once more. When this needs too much time, it reads the records in ranges of their numbers until the page is full. Each match has the exact meaning of the mode: a phrase search gives no record without the phrase. The outcome is `incomplete`. `reason` names the count of the matches, the records that the search read, and states that their order is incomplete. The same query with `time_limit` 0 has no limit. A stopped search ends its statement on the server.

   Search by meaning is off by default, as for a file (`eng_sk vectors on`). It needs the extension `vector` in the database, the vectors of `kb/collection_load.py vectors`, and the model of the knowledge base on this computer. The server compares each stored vector (`method`: `exact`). Without one of them the source names the cause, and the word search answers. The rules of `find_rules` have no vectors on a server, so their order uses the words.

   `python -B benchmarks/server_search.py` compares a file and a server with invented records. With `--file` and `--questions` it asks the questions of a real knowledge base. [Storage parity](../docs/storage-parity.md) lists each reader and writer.

   A runtime of an earlier version does not read `storage.json`. It answers from the files.


7. **Load a file into the server and change the writer.**

   One backend takes the changes of a collection. `stage` copies the file in batches, and a repeated call writes changed batches only. `compare` compares each record and a set of searches. `counts` holds `file_only`, `server_only`, `both` and `different`: the records by their key, without `run_id` and the times of the row. With the route `parallel`, the status `different` means that a record has two contents, and a record of one store is no difference. `switch` repeats both, then makes the server the writer. `stage`, `switch`, `create` and `vectors` show the plan, and write with `--save` only.

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py stage --kb software-engineering --profile team
   uv run --extra postgresql python -B kb/collection_load.py stage --kb software-engineering --profile team --save
   uv run --extra postgresql python -B kb/collection_load.py switch --kb software-engineering --profile team --to postgresql --grant reader --save
   uv run --extra postgresql python -B kb/collection_load.py status --kb software-engineering
   ```

   Exit code 0: complete. Exit code 1: complete, with refused, waiting or different records. Exit code 2: a fault, with `error` and `cause` on stderr.

   A record that the server cannot hold stands in `kb_refused` with its cause (`nul`, `encoding`, `type`, `check` or `key`). `--error-log FILE` writes each refused record of a new batch as one JSON line. The other records load, and the change of the writer continues. A record without the target of a reference loads, and `broken_references` counts it.

   `not_copied` names each object without a server form. An entry of the kind `table` keeps the file as the writer. Its reasons are a generated column, a column with the name `rowid`, a column name that the server uses itself, and two names with the same first 63 bytes. The rows of an entry of the kind `virtual table` stay in the original file only. A column with a declared type such as `DECIMAL` or `DATE` gets the type of its stored values: whole numbers, fractions or texts.

   `attachments` counts the files that records name, and `without_file` names each record without its file. `--media-root DIR` gives the folder for the paths of `media_reference`. Without it these paths count as `not_tested`. The command moves no file.

   `--grant ROLE` gives a role the right to read the records. It gives no right on `kb_refused`, `kb_origin`, `kb_batch` and `kb_change`. The command `rights` of item 5 gives and removes rights later. `--grant-offline ROLE` adds the rights that an offline copy needs: `SELECT` on `kb_copy`, `kb_origin`, `kb_refused` and `kb_change`. A repeated `switch` with a right and without `--route` leaves the route of the project. `readers` names each profile of the user file whose role has this right, and `other_readers` counts the further login roles. No reply names a role.

   After the change, the file loses its write permission. The marker `FILE.writer.json` names the writer and its generation. Each command that writes this file refuses with the cause `writer`; item 14 names the check. The server refuses each write of an earlier generation with SQLSTATE `ES001`, also a statement in plain SQL. An interrupted `switch` continues at its next call. Until then `change_of_writer` of `status` has the value `switching`. `status` reads the writer from the server then, and `writer` is null without a server profile.


8. **Load records into the present writer.**

   `load`, `withdraw`, `correct-literal` and `sources` write into the present writer, a file or the server. The rules are those of `kb/ontology.py` and `kb/load_sources.py`. `copy` names the store, and `revision` has the form `GENERATION.NUMBER`. `create` makes an empty collection on the server, so no SQLite file is necessary.

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py create --kb new-notes --profile team --save
   uv run --extra postgresql python -B kb/collection_load.py sources --kb new-notes --out work/out --source-list work/sources.jsonl --domain notes --domain-label Notes
   uv run --extra postgresql python -B kb/collection_load.py load --kb new-notes records.json --error-log work/errors.jsonl
   uv run --extra postgresql python -B kb/ingest_loop.py --kb new-notes --work work --source-list work/sources.jsonl --error-log work/errors.jsonl --once
   ```

   `sources` reads the stored output of `kb/extract.py` in `--out` and extracts nothing. `vectors --index FILE` takes the vectors of a file of `kb/vector_index.py`. A vector belongs to a text by the digest of the text, and no model runs. `absent` counts the texts without a vector. `search_kbs` compares these vectors in the modes `semantic` and `hybrid`: one statement compares the vectors, joins the order of the words and orders the matches. A role with a row rule, a filter or a corrected word needs the texts of the records, so the process joins the two orders.

   Each of these commands adds the absent tables and columns of the present layer in one transaction. Before the change it tests the kind and the version of the database and the version of the layer, and after the change each table and column. A fault leaves the earlier layer in use. A new table gets the rights that a role has on each table of the collection. A role with a right on some tables gets no right on the new one.

   The server stores no new conclusion. The stored derived facts are those of the last run on a file. `answer_goal` and `consult_case` run the rules again for one call.

   Each of these commands has an operation ID in its reply: `--operation-id ID`, or a new one. The server stores the ID with the change. When the answer of the server is lost, the command reads this receipt and gives `settled`. Without a connection it ends with the exit code 2 and `state`: `open` means that the result is unknown, and `not_started` means that the command wrote nothing. A command keeps no input for a later write.

   Repeat an open command with the same input: it takes the same ID, and no change happens twice. `settle` reads the receipts of all open writes of the project.

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py settle --kb new-notes
   ```

   Its states are `committed`, `not_committed`, `partial` (some transactions of `sources`; repeat the command) and `open`. The exit code 1 names a remaining open write. A write with an unreadable local record needs `--operation-id ID`: a receipt on the server closes it, and without a receipt it stays open until the command runs again with this ID. A file keeps no receipt of an operation.


9. **Return to a file.**

   `export` writes the complete present state into one file: records, refused records, views, triggers and word indexes. It writes in one transaction and compares the content with the server before the commit. A repeated export to the same file writes the changed rows only. When the project has an exported offline copy at another place, `export` writes no byte and names this copy: `refresh` writes into it, and `switch --to sqlite --file` takes it. `switch --to sqlite` makes this file the writer when the server took no change after the export.

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py export --kb software-engineering --to copies/software.sqlite3
   uv run --extra postgresql python -B kb/collection_load.py switch --kb software-engineering --to sqlite --file copies/software.sqlite3 --save
   ```

   An export writes `kb.json`, `checks.json` and `sources.jsonl` beside the file. A file of this name with another content stays, and `kept_files` names it. An interrupted export runs again with the same command.

   The original file keeps its earlier state and stays without a write permission. `storage.json` names the new file, and each write command refuses the original file and names the new one. The schema of the collection stays on the server with the state `retired`.


10. **Refresh the offline copy, and return after an outage.**

   `refresh` brings the offline copy to the present state of the server. It reads from `kb_change` the keys of the records that changed since the revision of the file, fetches these records only, and writes them in one transaction. `fetched_rows` counts them. Before the commit it compares the count of the records of each table with the server. When the tables or the content of the file differ, when the server holds refused records, or when the role has no right on `kb_change`, the command reads each record, compares it with the server and writes the changed rows; `fetched_rows` is then null. `--grant-offline` gives this right. The earlier content answers until the commit. After a stopped refresh, the next reader gets the earlier content back from the journal of SQLite, and this reader needs the right to write the file. Changed pages above 1 GiB go into the file before the commit, and a reader then waits for the end of the refresh. `--to FILE` names the first place and changes `offline_copy`. For another place, move the file with `FILE.copy.json` and `FILE.writer.json` first. The original file of a `switch` is no target. No program of this package starts a refresh by itself.

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py refresh --kb software-engineering --to copies/software.sqlite3 --save
   uv run --extra postgresql python -B kb/collection_load.py refresh --kb software-engineering --save
   uv run --extra postgresql python -B kb/resources.py storage check --kb software-engineering
   ```

   The status `unchanged` means that the server holds the revision of the file: the receipt gets the new time only. When the content of the local file differs from its receipt, `changed_file` names a record `NAME.changed-SHA12.jsonl`: the digests, the time, the revision of the server, and one line for each row that differs between the local content and the new one. The refresh writes no second database file. A local file that the program cannot read stops the refresh and stays in its place. A server with row rules for the role gives no copy, and the cause is `permission`.

   After an outage, the first reply of the server holds `returned` with the start and the end of the outage, `pending_writes` and `settlement` (`complete` or `open`). The return of the service does not end the settlement: run `settle` for that. Before the return, the call compares the server, the database, the rights, the tables and the revision with the known state. `state` of `storage show` holds these values.

   A server with another identity, or with an earlier revision than the last known one or than the offline copy, does not replace the offline copy. Look for the cause first. `storage accept` takes the present server as the known one:

   ```sh
   uv run --extra postgresql python -B kb/resources.py storage accept --kb software-engineering
   uv run --extra postgresql python -B kb/resources.py storage accept --kb software-engineering --save
   ```

   The state stands in the folder `engineering-skills/storage` of `XDG_STATE_HOME` (default `~/.local/state`), with the mode 600. It holds no address and no role. A runtime of an earlier version refuses a `storage.json` with `permitted_age_hours` and a profile with `test_first_seconds`, `test_most_seconds`, `lock_seconds`, `repeat_seconds`, `rest_seconds` or `programs`: remove these keys before a return to it.


11. **Publish selected records to a shared collection.**

   `kb/publication.py publish` shows one release of a private project, and writes exactly the release that you approved. The selection names the records:

   ```json
   {"publish": {"rules": ["RULE_ID"], "facts": ["FACT_ID"]}, "library": {"name": "LIBRARY", "members": ["MEMBER_ID"]}}
   ```

   `publish` also takes `meanings`, `entities`, `domains`, `passages` and `statements`. `--audience PROFILE` names a reader: a profile of the user file. `--grant ROLE` names a role without a profile. A new `--collection` starts empty, and `storage.json` keeps its bytes.

   ```sh
   uv run --extra postgresql python -B kb/publication.py publish selection.json --kb software-engineering --profile team --collection team --audience readers
   uv run --extra postgresql python -B kb/publication.py publish selection.json --kb software-engineering --profile team --collection team --audience readers --release TOKEN --save
   ```

   Read the reply of the first call, then give the value of its key `release` as `TOKEN`. A file with this reply is permitted too.

   - `members`: the action (`addition`, `revision`, `withdrawal`, `reference` or `derived`), the content, the present record, the source with its rights, and the effects. `reference` means that the collection holds an equal record. A derived fact goes as its rule and its premises, and each reader computes it.
   - `prerequisites`: each thing that a member needs and the release does not hold. The command adds none of them. A private premise below a selected fact holds this fact. A required library that your project holds, and that neither the package nor the collection holds, has the state `not_selected` and holds nothing: publish it too, or the receiver gets a library without it.
   - `private_text`: the place of a private path, address or key. The member is held, and the reply shows no text.
   - `withheld`: a text that stays in the project. The text of a passage goes out when the selection names the passage, and the text of a statement when it names the statement and the passage.
   - A restricted source: the text of a passage or a statement is held when `rights` states a restriction. Examples: `"redistribution": false`, `"status": "restricted"` or the words `internal use only`. A fact, a rule or a meaning of this source names the restriction in `effects`. The value null states no restriction. The command judges no other licence text: read `rights`.
   - `sets`: the members that a separate selection can publish. The command never makes a release smaller.
   - `audience`: the check with the identity of each reader. A profile without a connection gives `UNKNOWN`, and a role without a profile `UNDETERMINED`. The check runs again after the write. A reader that cannot read a member gives `FAIL` with `not_visible`, and `flags` then gives `FAIL` too. The publication is complete, and the exit code is 0.

   The right to read belongs to a complete collection. An audience with fewer readers than the collection has is held: use another collection.

   `--save` checks the rights, the release and the collection again, and writes all records, the rights and the receipt in one transaction. A changed record of the release gives the status `changed` with `target_changes`, and no write. After a lost answer, repeat the same call: `settled` is true, and `publication_id` names the one publication. Exit code 1 means that the reply names a held, changed or competing item.

   To correct a record, publish it again. To withdraw it, select `{"withdraw": {"facts": ["FACT_ID"]}, "valid_until": "2026-03-01"}`. Without a date, a rule gets the status `withdrawn`, and a fact leaves the collection: the publication keeps its content for the publisher. An earlier version of the rule keeps its end date in each project that used the withdrawn version, and `effects` names it. `{"withdraw": {"publication": "PUBLICATION_ID"}}` ends each member of one publication and gives each revised record its earlier content. An earlier rule version then has no end date again. A member that a later write changed is held. To give a withdrawn library again, publish it again.

   `received` gives the publisher the receipt: `checks`, and `audience` with the result of each reader. The reading after the write enters the receipt directly after the transaction. A command that stops between them leaves `UNDETERMINED` for the check `recipient`. Another reader gets no result of the readers, because this result tells that a hidden record exists.


12. **Receive a publication.**

   ```sh
   uv run --extra postgresql python -B kb/publication.py received --kb software-engineering
   uv run --extra postgresql python -B kb/publication.py activate --kb software-engineering --publication PUBLICATION_ID --save
   ```

   A published rule is an inactive candidate in each project, and it answers no question. `find_rules` then gives the count `inactive_candidates`. `activate` lets the rules of one publication answer in this project. `.engineering-skills/activations.json` keeps the choice with the SHA-256 of each rule: another text or version is a new candidate. A rule version ends in this project with the first later version that the project uses. An activation gives no right on the server. A rule of `switch`, `stage` or `load` needs no activation. `received --save` writes the shared members of a subject library below `engineering-libraries/imported/`. `collection_load.py export` and `switch --to sqlite` name the rules without an activation in `inactive_candidates`: the file holds them, and they answer in a project that uses the file without its receipt, or after the switch. A runtime of an earlier version shows a published rule as active.

   The earlier version ends at the start of this later version. An earlier end date that the source gives stays. When the own end date of the source is later than this start, the collection keeps it, and it holds again after a withdrawal of the later version.

   `received` shows the records that your role can read. The server cannot check the right to a removed record, so the list leaves its withdrawal out.


13. **Refresh a local variant of a shared collection.**

   ```sh
   uv run --extra postgresql python -B kb/publication.py refresh --kb software-engineering --profile readers --collection team
   uv run --extra postgresql python -B kb/publication.py refresh --kb software-engineering --profile readers --collection team --save
   ```

   This command writes into the file of the project, and the file stays the writer. `kb/collection_load.py refresh` of point 10 writes an offline copy. The table `kb_shared_base` of the file holds the original shared records.

   - `applied`: the shared record changed and the local one did not, or the record is new.
   - `kept_local`: only the local record changed.
   - `competing`: both changed. The local record stays, and the reply holds `original`, `shared` and `local`. Without a stored original, `original_state` is `unknown`.
   - `contradictions`: facts with one subject and predicate and different objects. Each fact stays.
   - `not_visible`: a record that left the collection or that your role cannot read any more. The local record stays.
   - `inactive_candidates`: published rules without an activation. The file gets none of them.
   - `held`: a record whose needed record your role cannot read.
   - `affected_decisions`: the decisions of the project that name one of these records.

   `--shared-revision REVISION` compares with this revision only. After a later write the status is `changed`, and the file keeps its bytes.


14. **Give a database file to a command.**

   Commands with a file argument, for example `kb/ontology.py --db FILE`, use this file and open no server. Each write command asks for the writer of the file before its first change, also before a lock file. It writes when the file is the present writer, and when no setting and no marker names a writer. It refuses these files, writes nothing and names the command to use:

   - A file of a collection with a server route, also in a clone without `FILE.writer.json`.
   - An offline copy. `refresh` and `export` alone write it.
   - Another file than `file` of the entry in `storage.json`.
   - A file of a collection with the route `parallel`.
   - A new file for a collection with a server route. The text names `refresh` or `export`, which bring a copy.
   - A file whose marker, `storage.json` or route has a fault: the writer is unknown.

   A write command repeats the check under the lock of the file, in each of its transactions. A `switch` can end while the command waits for this lock: the command then refuses and leaves the file as it is. When an earlier transaction of the same command ended before the `switch`, the text says that the file keeps it. `kb/update_kbs.py` with several databases stops only the database with the refusal: the reply names it with `written` false and `error`, the other databases get their update, and the exit code is 2.

   The check reads `FILE.writer.json`, `FILE.copy.json`, `storage.json` and the catalogue, and it opens no connection. It uses the project of the command and the nearest project above the file. A file belongs to a collection by its place in the catalogue or in a checkout, by `file` or `offline_copy` of the entry, or by the collection that its marker or its receipt names. On a file system without a difference between letter cases, another letter case of the path names the same file, also for a new file. A sample `mini-*` belongs to no collection. A fault of one collection stops no write to another one.

   A read command answers from its file. When this file is not the present writer, the command writes one JSON line to standard error, and its standard output and its exit code stay equal:

   ```json
   {"read": "FILE", "role": "earlier file", "not_read": "postgresql", "collection": "software-engineering", "profile": "team",
    "reason": "...", "command": "kb/collection_load.py refresh --kb software-engineering --save"}
   ```

   `role` is `earlier file`, `offline copy` or `other file`. `not_read` is `postgresql`, or the path of the file that takes the writes. `kb/resources.py --db FILE mcp` writes the line at its start, and each reply holds the same object in `copy`.

   After `switch` and `refresh --to`, a project can hold two files of one collection: the earlier file and the offline copy. The server is the writer. The knowledge server reads `offline_copy` only, and only for the causes of item 3. No program selects the earlier file by itself, and no command changes it.

   `--lock-seconds N` of the commands `kb/ontology.py`, `kb/row_write.py`, `kb/media_reference.py`, `kb/catalog.py`, `kb/knowledge.py`, `kb/index_structures.py`, `kb/merge_entities.py` and `kb/ingest_loop.py` limits the wait for the lock of another program on the file. The default is 1200, and 0 sets no limit.


15. **Make a backup and restore it.**

   ```sh
   uv run --extra postgresql python -B kb/server_admin.py backup --profile team --to backups/team_knowledge.dump
   uv run --extra postgresql python -B kb/server_admin.py restore --profile team_copy --from backups/team_knowledge.dump
   uv run --extra postgresql python -B kb/server_admin.py restore --profile team_copy --from backups/team_knowledge.dump --save
   ```

   `backup` runs `pg_dump` with the role that owns the tables. The archive holds the schema of the profile and the schema of each collection, also of a retired one and of one that another program loaded: the records, the history, the rights and the row rules at one moment. The reply names the revision of each collection, and `without_records` names a collection whose schema the database does not hold. The file gets the mode 600, and no backup replaces a file. An interrupted backup can leave `FILE.part`: remove it when no backup runs. The archive holds no role, no password and no other database.

   `restore` runs `pg_restore` in one transaction. It takes a new database: write its profile, then run `setup` with the same readers. A role that the rights of the archive name must exist on the server; `absent_roles` of a refused restore names the absent ones. A fault leaves the database empty, with its kind. Run `setup` again then, because the readers lost the right on `kb_database`. The restored database has another identity: a project that used the first one runs `storage accept`.

   A program with an earlier major version than the server refuses the work. The field `programs` of the profile names the two programs, each one as a list of words. The commands give the connection in the variables `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, `PGPASSWORD`, `PGSSLMODE` and `PGSSLROOTCERT`, and the archive goes through standard output and standard input. A program in a container gets the variables that the list forwards. Without `PGHOST` it uses the socket of its own server:

   ```json
   "programs": {"pg_dump": ["docker", "exec", "-i", "-e", "PGUSER", "-e", "PGDATABASE", "-e", "PGPASSWORD", "CONTAINER", "pg_dump"],
                "pg_restore": ["docker", "exec", "-i", "-e", "PGUSER", "-e", "PGDATABASE", "-e", "PGPASSWORD", "CONTAINER", "pg_restore"]}
   ```


16. **Write to both stores and read both stores with the route `parallel`.**

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py switch --kb software-engineering --profile team --to parallel --save
   ```

   The command makes an empty collection on the server when none exists, and it writes the route into `storage.json`. It copies no record. The file keeps its right to write, and it gets no `FILE.writer.json`. `server` of the reply is `created empty` or `present`, and `copied` is 0. `kb/resources.py storage set --kb software-engineering --route sqlite --save` returns the project to the file alone, and the server collection stays with its records.

   `load`, `withdraw`, `correct-literal` and `sources` of `kb/collection_load.py`, and `kb/ingest_loop.py --kb`, then write into the file and after it into the server:

   - The reply holds `stores` with the state of `file` and of `server`. `written` counts the new and the changed records of the server.
   - `needed` counts the records that a new record needs and that the server did not hold: its passage, its section, its edition, its document, its entities, its domains and its rules. No other record goes to the server.
   - `different` names a record that the server holds with another content. The record of the server stays, and `load --update` replaces it.
   - `held` names a record whose text names a place on this computer. It stays in the file. `withheld` names such a column of a source, which goes to the server empty. The private notes, their references and the replaced rows of the file never go to the server.
   - A withdrawal removes the record from each store that holds it. `absent` names a record that one store does not hold, and `in_no_store` names a record that no store holds.

   One operation ID names the write in both stores. `--operation-id` gives it, or the command makes one. The journal of the project in the state folder of the user holds the input and the state of each store until both stores hold the write:

   - A server without an answer leaves the write in the file. `open_store` is `postgresql`. The next write of this knowledge base sends it with the same ID, before its own records, and `sent_now` names it.
   - A file that another program locks for longer than `lock_seconds` leaves the write on the server. `open_store` is `sqlite`, and the next write into the file repeats it with the same ID.
   - When neither store takes the write, the command fails with the state `not_started`, and nothing changes.
   - After a stop of the program, `settle` compares the file and the server with the journal: `not_committed` means that no store holds the write, and `committed` means that both stores hold it.

   ```sh
   uv run --extra postgresql python -B kb/collection_load.py settle --kb software-engineering
   ```

   Two writers of one knowledge base write one after the other. A write of another program into the file, for example `kb/ontology.py load`, goes into the file only.

   Each tool of the knowledge server reads the file and the server. A private note comes from the file only.

   - `store` of a record is `file`, `server` or `both`. An equal record stands one time. The comparison leaves out `run_id`, `_created_at` and `_last_updated_at`.
   - An equal fact with two passages is one record, and `source_passages` names each passage with its store.
   - A record with one ID and two contents has `result` `CONFLICT`, `columns` with the names of the different columns, and `versions` with the record of each store. With detail `references`, `versions` holds the digests.
   - `search_kbs`: SQLite orders the records of the file, and PostgreSQL orders those of the server. The reply joins the two lists by place, the file first at an equal place. The row of the source holds `stores` with the state, the count and the revision of each store.
   - `total_is_maximum` of a page is true when a store gave its first records only: a record of both stores can then count two times.
   - `answer_goal`, `consult_case`, `find_rules`, `meanings` and `impact`: the program puts the rows that the server does not hold, or that the file wrote later, into temporary tables of its connection. PostgreSQL then computes over the records of both stores. `stores.records` names the store of each fact, rule, passage and meaning of the reply. The first call for a state of the file copies these rows, and the next calls of the process use them again.
   - The snapshot of a page holds the revision of both stores. A change of one store refuses the next page.
   - A store without an answer leaves the records of the other one: `outcome` is `incomplete`, `stores` names the store, and `server_copy` holds the start of the outage, the time of the next test and the open writes.

   The views `browse`, `open_record`, `graph_neighbors` and `random_graph_start` of the local page read the file only.

   A process keeps one connection for each profile between two calls. Each reuse sets the role, the `search_path` and the settings back.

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

   Direct checkout launch uses the code checkout as the data root by default. Use `mcp --data-root CHECKOUT` to designate another checkout. The optional `--config FILE` takes precedence over the direct runtime's `MCP_CATALOG` setting in `.env`; both add project aliases only. Bound launch reads the project's `data.json`. Missing data leaves writing and routing available. Close the stdio session before replacing data or when a writer needs the read transaction to end.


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

   `answer_goal` says why one statement holds, is `contested` or does not hold: `{"kb":"software-engineering","triple":["my:outage","rdf:type","se:Incident"],"observations":[{"id":"o1","triple":["my:outage","rdf:type","se:Outage"],"origin":"log","evidence_id":"log-1"}]}`. `consult_case` takes `observations` without `triple` and returns every conclusion of the task. `unread_observations` names each observation that no active rule reads, with the reason: an empty list of conclusions says nothing about it. [The ontology guide](ONTOLOGY.md#answers-for-one-goal) defines each key.

   A page holds `limit` rows (default 1000, no upper limit) of the long lists: `why`, `why_not`, `facts` and `sources`, or `conclusions`, `questions` and `withdrawn`. `totals` counts the rows of each list. Every page holds all other keys in full, for example `status`, `claims`, `contradictions`, `checks`, `dated`, `note`, `ended`, `outside_dates` and `inactive_rules`. While `page.has_more` is true, repeat the call with `offset` from `page.next_offset` and `snapshot` from `page.snapshot`. A premise in `why` can name a fact of a later page, and a `passage_id` can name a row of `sources` of a later page. Each page runs the rules again, so a larger `limit` saves time. A `limit` of `page.total` gives every row in one page.

   `find_rules` ranks all text rules of a KB for a task: `{"kb":"software-engineering","task":"Replace the pump of cooling loop 2 without a stop of the plant."}`. It takes `kb`, `task`, `answers`, `show`, `order`, `as_of`, `limit` (default 200, no upper limit), `offset` and `snapshot`. The position is a reading order and no evidence. [The ontology guide](ONTOLOGY.md) describes the ranking.

   An error names the refused observation, date or triple. Correct it and repeat the call. After the error `restart at offset 0`, the question, the date or the database changed: repeat the first call without `offset` and `snapshot`.


8. **Name the vector model of a KB.**

   The file `kb.json` beside a database can hold the key `vectors`. A text names one definition file for each database of the folder: `{"vectors": "definition.json"}`. An object names one definition file for each database file: `{"vectors": {"bridges.sqlite3": "a.json", "roads.sqlite3": "b.json"}}`. Each path is relative to the folder of `kb.json`. A database without a name in the object uses the settings of the user. The key `further_vectors` holds a list of definition files and model names that a search with `vector_models` uses beside this model. [Search by meaning](../docs/kb-vector-search.md#a-model-for-one-knowledge-base) describes the definition file.
