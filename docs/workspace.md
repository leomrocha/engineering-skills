# Keep the work state of a project on a PostgreSQL server

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

The work state of a project holds its tasks, stages, attempts, decisions, goals and reported work. Its default form is the file `state.json` in the private state folder of the user. A new project can keep these records in a work database of PostgreSQL. An existing project keeps its file, and no command moves its records.

## Start a project with its work state on a server

Run the commands from the project directory with the launcher of the [subject libraries](libraries.md#commands): `harness/workspace.py` takes the place of `scripts/package.py library`. Without `--save`, a command writes nothing and gives `planned`.

1. **Prepare the database.** The administrator runs [`kb/server_admin.py setup --kind work`](../kb/RESOURCES.md#prepare-a-postgresql-server) with one `--writer` for the owner of the tables and one `--reader` for each person. The database holds no knowledge base.
2. **Make the tables.** The owner of the tables runs `harness/workspace.py install --profile OWNER --save`.
3. **Make a workspace.** A person runs `harness/workspace.py create --profile NAME --workspace ID --save`. `--title` adds a title, and the command removes a title with private text and names it in `removed`. This person gets the rights `read`, `contribute`, `assign`, `publish` and `administer`.
4. **Select the server.** In the folder of the new project, run `harness/workspace.py start --profile NAME --workspace ID --work-state postgresql --save`. The command writes the settings file of the project and names its path in `file`.
5. **Check the selection.** `harness/workspace.py show` gives the form, the time of the last read and the records that wait in the local file.

The environment variable `ENGINEERING_SKILLS_WORKSPACE_FILE` gives the path of the settings file. Its default value is `.engineering-skills/workspace.json`, and a relative path starts at the project. Set the same value for each program of the project, also for the hooks of the client. When the variable names no file, a command says so on standard error and uses `state.json`.

`start` refuses `postgresql` for a project whose `state.json` holds work records, and names their count. `create` and `start` refuse the role that owns the tables: the server applies no row rule to this role.

```json
{"version": 1, "workspace": "bridge-team", "profile": "desk", "work_state": "postgresql", "share": []}
```

- `workspace` and `profile`: the workspace, and the profile of the work database in the user file `postgresql.json`.
- `work_state`: `local` or `postgresql`. The default is `local`.
- `share`: the record types that this project can send to the board. The default is an empty list.

## Records that stay on the computer

- The settings, sessions, permissions and DreamOn keys stay in `state.json`.
- A record with private text in its ID or in a field stays in `state.json`: an email address, a key, a path below a home folder, or another finding of `private_findings` in `harness/library.py`.
- The project inventory, the project roadmap, the private passages in `acquisition.sqlite3`, and the files `collector.sqlite3`, `failure-observation.sqlite3` and `dreamon.sqlite3` stay local files. `dreamon.sqlite3` stands in `_local/statistics/` of the project.

The key `work_waiting` of `state.json` holds each work record that the server does not hold, with its reason. A read gives these records and the server records together.

## A server without an answer

- No copy of the server records stands on the computer. Without the server, a read gives the records of `state.json` only: the private records and the changes that wait.
- A command and a hook read and write the server directly. Without an answer, each one names the cause and leaves its change in `state.json`. The next command or hook that reaches the server sends the change. A command that only reads leaves it in the file, and `show` counts it in `not_sent`.
- A hook waits at most `hook_seconds` of the profile, 1 second by default, for the connection, for each statement and for a lock of the server. After the first fault, this hook asks the server no more. One read of a server on the same computer took 0.1 second, with the start of the driver.
- A hook does not wait for another command of the project. While a command writes, the change of the hook stays in `state.json`, and the next write sends it.
- A program writes each change into `state.json` first. After a stop at any point, the next command that writes a record sends it.
- An entry that a program added to a list without the server, for example to `history`, goes behind the entries of the server.

## A conflict between the file and the server

A conflict exists when the server record changed after the local change started, for example from a second computer with the same user and the same path. Both records stay. The project reads the local one, and `show` names it in `conflicts`. Run `harness/workspace.py settle KIND/ID --keep local --save` or `--keep server --save` to end it. Without `--save`, the command shows both records.

When a hook changes a record during a command that changes the same record, the command stops and names the record. The change of the hook stays. Run the command again.

## Share work in the workspace

The board of a workspace holds tasks, decisions, handoffs and messages. A project shares the types that `share` names. Its form of the work state can be `local` or `postgresql`.

1. **Give the rights.** An administrator runs `harness/workspace.py member ROLE --profile NAME --workspace ID --permission read --save` for each right. ROLE is the login role on the server, and `notice` names a role that the server does not have. `--start` and `--until` set its time, and `--end` ends it.
   - `read`: read the board.
   - `contribute`: keep the work state on the server, and send tasks and messages.
   - `assign`: send handoffs.
   - `publish`: send decisions.
   - `administer`: give and end rights.

   A member without `read` sends the types of its other rights. It reads its own sent records, and no record of another member.
2. **Name the shared types.** Run `start` with one `--share TYPE` for each type.
3. **Send a record.** Give JSON on standard input, or name an own record with `--record`:

   ```sh
   echo '{"id": "seal", "object": "feed pump", "goal": "measure the seal", "status": "open", "artifact": {"name": "drawing", "revision": "C"}, "open_checks": ["leak test"]}' | python harness/workspace.py send task --save
   python harness/workspace.py send decision --record decision-ID --save
   ```

   - The reply names each absent field in `missing` and each removed private text in `removed`. A line with private text becomes `[private text removed]`.
   - `--operation` gives the operation ID. The same operation ID sends one record one time, so you can repeat a command without an answer.
   - A source of a record names `collection`, `record` and `revision` of a knowledge record. `missing` names each absent part of a source, also for a source that is a text. A text such as `seals/statement/st-1` names a knowledge record too, and the readers of this record get the text.
   - `--attach FILE` adds a file to a message. A file with private text in its name or in its content stops the command.
4. **Read the board.** `eng_sk recall` gives the key `workspace` beside the own records. `eng_sk workspace TEXT` and the tool `eng_sk_workspace` of the action service give the board only, as `harness/workspace.py board TEXT` does. A text selects the records that hold each of its words, and then the records that name its object, as for the own records. `match` gives the reason. Each row names its workspace, sender and origin. A shared record gives no permission.
5. **Continue a task.** Send the task again with the same `id` and the new fields. The board keeps each version and shows the last one with its sender.
6. **Read the changes.** `harness/workspace.py news --save` gives the changes after the last read place of the project. The command waits for each open change of this board, so no later read gives an earlier change. Work in another database of the server has no effect.

### Texts that come from a knowledge collection

A program gives a shared record with knowledge sources only after it read each source with the knowledge profile of the reader. Otherwise `held` names the record, its sender and the reason: the role has no right, the database does not answer, or the source names no complete record. The sender reads its own record without this check.

### Start of a session and the end of a membership

The start of a session reads the board on the server. It names the count of the shared records and the newest 20 with type, ID, sender and project. It shows no text of a record and opens no knowledge source. Without an answer in `hook_seconds`, it says that the board is not available, and the session starts.

A read of the board gives no row when the right `read` ended, when the server refuses the login, or when the server does not answer. `reason` names the cause. A fault of the board ends no `eng_sk recall`: the key `workspace` names the reason beside the own records.

## Limits of the protection

- The owner of the tables and a superuser of the server pass each row rule. Give their passwords to no member.
- The check of the knowledge sources is a check of the program. The row rules of the server know no knowledge right: a member with the right `read` can read a text of `held` with an own SQL statement. Send no text to a workspace whose members must not see it.
- A member who read a text can keep it outside the program. This program keeps no copy of the board.
- `private_findings` finds the forms of private text that it knows. Read the reply of a command without `--save` before you send a text.

## Return to the local file

Remove the settings file: `harness/workspace.py show` names its path in `file`. The project then reads `state.json`, and the records of the server stay on the server. No command copies them back.
