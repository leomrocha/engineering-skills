# Keep the work state of a project on a PostgreSQL server

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

The work state of a project holds its tasks, stages, attempts, decisions, goals and reported work. Its default form is the file `state.json` in the private state folder of the user. A new project can keep these records in a work database of PostgreSQL. An existing project keeps its file, and no command moves its records.

## Start a project with its work state on a server

Run the commands from the project directory with the launcher of the [subject libraries](libraries.md#commands): `harness/workspace.py` takes the place of `scripts/package.py library`. Without `--save`, a command writes nothing and gives `planned`.

1. **Prepare the database.** The administrator runs [`kb/server_admin.py setup --kind work`](../kb/RESOURCES.md#choose-the-storage-of-a-project) with one `--writer` for the owner of the tables and one `--reader` for each person. The database holds no knowledge base.
2. **Make the tables.** The owner of the tables runs `harness/workspace.py install --profile OWNER --save`.
3. **Make a workspace.** A person runs `harness/workspace.py create --profile NAME --workspace ID --save`. This person gets the rights `read`, `contribute`, `assign`, `publish` and `administer`.
4. **Select the server.** In the folder of the new project, run `harness/workspace.py start --profile NAME --workspace ID --work-state postgresql --save`. The command writes `.engineering-skills/workspace.json`.
5. **Check the selection.** `harness/workspace.py show` gives the form, the time of the last read and the records that wait in the local file.

`start` refuses `postgresql` for a project whose `state.json` holds work records, and names their count. `create` and `start` refuse the role that owns the tables: the server applies no row rule to this role.

```json
{"version": 1, "workspace": "bridge-team", "profile": "desk", "work_state": "postgresql", "share": []}
```

- `workspace` and `profile`: the workspace, and the profile of the work database in the user file `postgresql.json`.
- `work_state`: `local` or `postgresql`. The default is `local`.
- `share`: the record types that this project can send to the board. The default is an empty list.

## Records that stay on the computer

- The settings, sessions, permissions and DreamOn keys stay in `state.json`.
- A record with private text stays in `state.json`: an email address, a key, a path below a home folder, or another finding of `private_findings` in `harness/library.py`.
- The project inventory, the project roadmap, the private passages in `acquisition.sqlite3`, and the files `collector.sqlite3`, `failure-observation.sqlite3` and `dreamon.sqlite3` stay local files.

The key `work_waiting` of `state.json` holds each work record that the server does not hold, with its reason. A read gives these records and the server records together.

## A server without an answer

- A hook asks no server. It reads `work-cache.json`, the copy of the last read, and leaves its change in `state.json`. The next command sends the change.
- Each other command does the same after an outage. It names the cause and the age of the copy on standard error.
- A command writes each change into `state.json` first. After a stop at any point, the next command sends it.

## A conflict between the file and the server

A conflict exists when the server record changed after the local change started, for example from a second computer with the same user and the same path. Both records stay. The project reads the local one, and `show` names it in `conflicts`. Run `harness/workspace.py settle KIND/ID --keep local --save` or `--keep server --save` to end it. Without `--save`, the command shows both records.

When a hook changes a record during a command that changes the same record, the command stops and names the record. The change of the hook stays. Run the command again.

## Return to the local file

Remove `.engineering-skills/workspace.json`. The project then reads `state.json`, and the records of the server stay on the server. No command copies them back.
