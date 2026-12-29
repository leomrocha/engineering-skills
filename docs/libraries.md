# Share a subject library

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

A subject library groups procedures, rules, knowledge, terminology, grammars and examples of one subject. A manifest names the members, the digest of each file, the rights and the sources. You can list, check, resolve, pack and import a library without the engine.

A library gives no permission. No command of this page changes a permission or activates a procedure. Only `library stage` runs a file of a library: it runs the test cases of one procedure in the isolated worker and stores an inactive revision in the journal. A procedure of a library runs for a request after a stage and `eng_sk activate`. See [Reuse and compile engineering procedures](procedure.md).

## Commands

Run the commands from the project directory. `ROOT` is the runtime directory. In a project with a binding, use `.engineering-skills/run.py scripts/package.py library ...`.

```sh
library() { uv run --offline --no-sync --no-cache --project "$ROOT" python -B "$ROOT/scripts/package.py" library "$@"; }
library catalogue
library catalogue --subject "mechanical engineering"
library show unit-conversion
library check unit-conversion
library resolve joints
library resolve joints --use unit-conversion --phase check
library complete engineering-libraries/joints.json --write
library build joints joints.zip
library build joints shim.zip --member shim-thickness
library import shim.zip
library stage joints shim-thickness
```

`LIBRARY` is an ID, a manifest path or an archive path. A value that names an existing file is a path. Each reply is one JSON object with exit code 0. A refusal is one line on standard error with exit code 2.

- `catalogue` lists the libraries of the package and of the project, and the imports. `--subject` selects a library when all words of the text stand in one of its subjects. A text without spaces between its words matches as one word. `subjects` lists the known subjects. The reply holds every row. `--limit` gives a page, and `next` gives the command for the next page. `unreadable` names each manifest that has no readable form, and each import whose manifest changed, with the reason.
- `show` gives the complete statements, and for a procedure the goal, inputs, outputs and interface of its contract. `registered` lists the revisions in the journal with the same contract and files.
- `check` compares each file with its digest.
- `resolve` finds the required libraries of a library on this computer, see [Required libraries](#required-libraries). It writes no file and downloads nothing.
- `complete` computes `files` from the members and changes no other field. Without `--write` it only shows the result.
- `build` writes an archive and the receipt `ARCHIVE.sha256`. It stops at a file that is `changed`, `absent` or without a digest, at an invalid member, at a link and at a private text, and it names each one. `--accept CODE` accepts one private text that the program found, see [Private text](#private-text). It overwrites nothing. The same library gives the same archive bytes. `--member ID` packs the selected members only, see [Share between two projects](#share-between-two-projects).
- `import` writes the library of an archive in its own folder of the project, as an inactive candidate.
- `stage` tests one procedure of a library with the files of this library and stores an inactive revision in this project.

## Places

- Project: each file `engineering-libraries/*.json`. Its paths are relative to the project directory.
- Package: the manifests in the key `libraries` of `engineering-package.json`. Their paths are relative to the package root.
- Import: `engineering-libraries/imported/ID/DIGEST16/engineering-library.json`. `DIGEST16` is the first 16 characters of the digest of the library. The commands refuse an import whose manifest has another ID or digest than its folder. The paths are relative to this folder.
- Archive: `engineering-library.json` in the root. The paths are relative to the root.

Another manifest path has the folder of the manifest as its root. Two libraries can name the same file. A library of the package has no priority over a library of the project. When two different libraries have the same ID, the commands ask for a manifest path and give the complete path of each manifest. A link to a manifest in `engineering-libraries/` has the project directory as its root. Two manifests with the same digest are one library, and `also_in` names the second one.

## Write a manifest

Save this example as `engineering-libraries/joints.json`. `procedures/shim.json` is a contract that `eng_sk stage` reads.

```json
{"format_version": 1, "id": "joints", "version": "1", "title": "Flange joints",
 "subjects": ["mechanical engineering"],
 "members": [
   {"id": "shim-thickness", "kind": "procedure", "path": "procedures/shim.json", "phase": "use"},
   {"id": "joint-terms", "kind": "terminology", "path": "terms/joints.json", "phase": "use"},
   {"id": "shim-cases", "kind": "check", "path": "checks/shim.json", "phase": "check", "optional": true}],
 "requires": [{"library": "unit-conversion", "versions": ["1"], "members": ["convert-unit"], "phase": "use",
               "optional": true, "reason": "converts a gap in inch"}],
 "interfaces": [{"id": "Invented gauge format", "revisions": [2]}],
 "rights": {"license": "LicenseRef-MITNC-1.1", "path": "LICENSE"},
 "sources": [{"id": "NOTE-4", "revision": 1, "locator": "page 3"}]}
```

Then run `library complete engineering-libraries/joints.json --write`. It adds `files`, a map from each path to its SHA-256 digest.

- `format_version`, `id` and `members` are required, and `id`, `kind` and `path` of a member. Each other field is optional. `absent` names an optional field that the manifest does not state, and the reply holds `null`. State only what you know: a library without a version, a licence or a source stays usable.
- An ID has lower-case letters, digits and single hyphens. `LIBRARY/MEMBER` identifies a member.
- `kind` is `procedure`, `rule`, `knowledge`, `terminology`, `grammar`, `example`, `check`, `reference`, `skill` or `profile`.
- `phase` is `use` (a run or a reader needs the member), `check` (its checks need it) or `build` (its author needs it).
- `rights` of a member replaces the rights of the library for this member. `path` names the licence text.
- `base` of a member names the definition that this member changes, see [Project variant](#project-variant).
- `files` holds the file of each member, each licence text, and the `entry` and `dependencies` of each contract. The manifest repeats no other field of a contract.
- `requires` names the libraries that this library needs, and `interfaces` the interface revisions that it can use. See [Required libraries](#required-libraries).
- The digest of a library covers all fields of the manifest. White space and the order of the keys do not change it.

After a change of a file, raise `version` and run `library complete` again.

## States and recovery

`status` of `check` is `COMPLETE` when each member is `complete` and each other file of the manifest has its digest. `usable` lists the members that you can use now.

- `complete`: each file has its stated digest.
- `changed`: a file differs. `stated` and `present` give the two digests. Get the original file, or run `library complete` when you accept the change.
- `absent`: a file is not there. Get the file from the owner of the library.
- `no_digest`: the manifest states no digest for a file. The member stays usable. Run `library complete`. For an import, the owner of the library does it: `--write` refuses the manifest of an import.
- `invalid`: the manifest states a wrong `id`, `kind` or `path` for this member, its contract is not readable, or a link leaves the library. `problems` names the place and the rule.

A defect of the licence text gives the member its state, and the member stays in `usable`. A defect of one member leaves the other members usable. A wrong value in an optional field of the library or of a member removes this field only, and `problems` names it. A member with unreadable `rights` does not get the rights of the library. `unknown_fields` names a field that this version does not read. `other_files` lists the files in `files` that no member needs. For an archive, `unlisted` names the entries that the manifest does not list. `check` reads an archive without extraction.

## Required libraries

`library resolve LIBRARY` follows `requires` from library to library. The providers are the libraries of the package, of the project and of `--use`. An import is a provider only with `--use`. The program reads their files, runs none of them, and stores no choice.

A row of `requires`:

- `versions` lists the versions that fit, as exact texts. The program knows no range such as `>=2`. Without the field, each version fits.
- `members` lists the members that must be usable. Without the field, these are the members that are not `optional` and that belong to a followed phase.
- `phase`: the program follows `use` and a row without a phase. `--phase check` and `--phase build` add these rows.
- `optional`: the program shows the row and does not follow it. `--use` with this library follows it, and the requirements of the added library count. When only `optional` rows bring this library, each of these rows counts like a required one: a library that does not fit gives `CONFLICT`, `FAIL` or `UNKNOWN`. In each other case the row leaves the result unchanged, also when another library needs the same library, and `state` names the difference.

A row of `interfaces` with an `id` in the form `LIBRARY/MEMBER` names a procedure of another library. The procedure fits when its contract states one of the `revisions` as `definition.interface.revision` or in `definition.interface.supports`. The program checks this beside the version. An `id` in another form stays a statement without a check. When no row of `requires` names the library, the row has `left_out` `interface only`: it counts when another library needs this library, also a row with a wrong value. A row without a readable `id` always gives `UNKNOWN`.

Example: `joints` needs version 1 of `length` with interface revision 1. The project holds version 2 with revision 2.

```json
{"requires": [{"library": "length", "versions": ["1"], "members": ["convert"]}],
 "interfaces": [{"id": "length/convert", "revisions": [1]}]}
```

The reply has the result `FAIL`. `reasons` holds `version 2, required 1` and `interface revision 2 of convert, supported 2, required 1`.

One combination holds one library for each ID. The program chooses a library when exactly one fits. It never chooses between two libraries that fit, and it never takes a library with another ID.

### Result

`flags` holds the result, the missing items and the validity. The first line that applies gives the result:

- `CONFLICT`: the requirements on one library disagree. The given library and each `--use` count as a requirement. `needs` gives the path and the versions of each one. Change one requirement, or remove the `--use`.
- `FAIL`: a required library is absent, or no local library with this ID fits. `reasons` names the version, the member, the file or the interface. A `refused` file has its reason, for example `Permission denied`. Get the library or the file from its owner. For a library outside the project, give its archive with `--use`.
- `UNKNOWN`: a library does not state a version, an interface revision or `supports` that the comparison needs, or the program cannot read a stated interface or a requirement. `reasons` tells the two causes apart. The library stays in the combination. Ask its owner for the item in `missing`.
- `INCONCLUSIVE`: two or more libraries fit. `choices` gives the result with each one, and its `problems` holds only the problems that this choice adds. The other problems stand one time in `problems` of the reply. Repeat the command with `--use DIGEST`. When each choice has `FAIL` or `CONFLICT`, no combination exists on this computer.
- `PASS`: each followed requirement has one library that fits. One exception: an `optional` row on a library that the combination holds for another reason can have the `state` `not_met` or `unknown`. `PASS` gives no permission and does not prove that the content is correct.

`information` is `INCOMPLETE` when an item is missing, also beside `PASS`. For example, a library without the field `requires` does not say what it needs. A failure of one requirement leaves the other libraries in the reply.

### Reply

- `libraries`: the given library and each chosen library, with `paths` from the given library and the state of each member. `needed` marks the members that the requirements use. `registered` lists the stored revisions of a procedure and names the active one: such a procedure needs no new `eng_sk stage`.
- `requirements`: each row of `requires` with its `path`, its `state` and all local `providers` with the reasons. `state` is `met`, `unknown`, `choice`, `absent`, `not_met`, `conflict` or `left_out`. `left_out` gives the cause: `optional`, `phase check`, `phase build` or `interface only`. `same_member` names members with the same ID in other libraries. An equal ID does not prove equal content.
- `problems`: one row for each library with a problem. For `absent`, `not_met` and `conflict`, `candidates` lists the imports with this ID. Repeat the command with `--use` and the `digest` of a candidate.
- `units`: the libraries that you share together, each unit after the units that it needs. Libraries that need each other are one unit.
- `cycles`: the path of each cycle. A cycle is no error, because a library runs nothing. For each dependency in a cycle, the reply gives the shortest cycle.
- `combination`: one digest for the chosen libraries, or `null` when a requirement has no library. Equal digests mean equal manifests. To get a combination again, give the digest of each library with `--use`.
- `unused`: each `--use` that no requirement needs.

`check`, `build` and `import` handle one library. They do not look for its required libraries.

## Share between two projects

The owner of the first project selects the members and packs them. The second project imports the archive, tests the procedure and activates it. The commands work with files on this computer.

```sh
# First project
library build joints shim.zip --member shim-thickness
# Second project
library import shim.zip
library stage joints shim-thickness
eng_sk activate shim-thickness NEW --previous OLD --reviewer REVIEWER
# Return to the earlier revision
eng_sk activate shim-thickness OLD --previous NEW --reviewer REVIEWER
```

`NEW` is `revision` in the reply of `library stage`, and `OLD` is `active`. When `active` is `null`, leave out `--previous`.

Four kinds of information stay apart:

- Shared definition: the files of a library. An archive holds it.
- Project variant: a member of an own library with the field `base`. An archive holds it when its owner selects it.
- Local binding: the active revision with its host in the journal, and `.engineering-skills/`. No archive holds it.
- Project preference: the controls and the stored selections in the journal, and `--use` of a call. No archive holds it.

### Select the members

`--member ID` packs this member with the files and the licence text that it needs. Repeat the option for each member. The fields `members` and `files` of the archive hold the selected members only. The other statements of the library stay as you wrote them, and they can name an omitted member or a private matter: `title`, `subjects`, `requires` with its `reason`, `interfaces`, `sources`, `rights` and each field in `unknown_fields`. The program does not search them for the names of omitted members. Read these statements before you share the archive. A defect or a private text of another member stops nothing. `members` lists the packed members, and `omitted` the other ones: the receiver does not get this list. The archive has the ID and the version of the complete library and another digest. A finding in `engineering-library.json` counts the lines of the manifest of the archive.

The contract of a procedure holds `owner`, `source`, `conditions` and test cases. They enter the archive as stated. Read them before you share the archive, see [Private text](#private-text).

### Import the archive

The import starts no program, writes no journal and changes no file outside its folder. An own library, file or procedure of the project stays as it is, also with the same ID or path.

- `state`: `imported` for a new folder, `completed` when an earlier import had a part of the files, `unchanged` when the command wrote nothing.
- `status`, `members` and `usable` have the meaning of `check` for the files in the folder.
- `left_out` names each file that did not enter, with its reason. The other members stay usable. Get an intact archive and repeat the command: it writes only the absent files.
- `unlisted` names the entries of the archive that the manifest does not need. They stay out.
- `same_id` lists the other libraries of this computer with this ID.
- `selections` gives the operation of each procedure and its present active revision. It is `null` with `selections_reason` when the journal is not readable.

A file without a stated digest enters, and its state is `no_digest`. A database and a file in a reserved folder such as `node_modules` stay out. A file with the name `AGENTS.md`, `AGENTS.override.md`, `CLAUDE.md`, `CLAUDE.local.md` or `GEMINI.md` stays out in each folder, because a client can read it as an instruction of the project. The owner of the library gives such a file another name. Capital letters do not count in these names. A file in the folder with other content stays, and `left_out` names it: it can be an edit of the project. Remove this file and repeat the import to get the shared content. The import refuses a link in place of its folder. A stop during the import leaves no visible library, because the manifest comes last. Repeat the command. A stop by the operating system can leave one hidden temporary file, such as `.r5rol_yo`, in a folder of the import. No command reads it, and a repeated import does not remove it. You can delete it when no import runs.

An import is a candidate. An ID selects a library of the project or of the package first, and an import only when nothing else has this ID. When several imports have the ID, give the manifest path. `library resolve` uses an import only with `--use`. `eng_sk recall` can show a file of an import, and its path starts with `engineering-libraries/imported/`. A change of the manifest in the folder makes the import unreadable, and the reason names the two digests. Remove this manifest and repeat the import. To change a definition, write a [project variant](#project-variant). To remove an import, delete its folder. The stored revisions stay in the journal.

### Test and activate the procedure

`library stage LIBRARY MEMBER` takes the files from the library and not from the project. It refuses a file that is `changed`, `absent` or a link, and it stores nothing when a test case fails. The reply has the fields of `eng_sk stage` and these:

- `library`: the ID, the version, the digest and the member.
- `active`: the present active revision of the operation, or `null`. The stage does not change it.
- `requirements`: the result of `library resolve` with the same `--use`. A `FAIL` does not stop the stage, because the requirement can concern another member. Read it before the activation.

The same definition has the same revision in each project on the same host. Another host needs its own stage. The activation, its reviewer and the history belong to each project.

Two commands return to an earlier revision:

- `eng_sk activate OPERATION OLD --previous NEW --reviewer REVIEWER`: both revisions stay usable, and you can activate `NEW` again.
- `eng_sk rollback OPERATION OLD --previous NEW --reviewer REVIEWER`: `NEW` stays stored and goes into quarantine. A later activation of `NEW` ends with `no eligible procedure`. `--to-inactive` in place of `OLD` ends a first activation without an earlier revision.

A return changes the next runs only. It does not undo the external effects of an earlier run.

### Project variant

To change a shared definition, copy its files into the project, change the copy and name it in an own library. State the origin in the member:

```json
{"id": "shim-thickness", "kind": "procedure", "path": "procedures/shim.json",
 "base": {"library": "joints", "member": "shim-thickness", "version": "1", "digest": "SHA-256 of the library"}}
```

`library` and `member` are required in `base`. A new version of the base never changes the variant. `library show` gives `base_state` with `found`, the libraries of this computer with this ID, and `state`:

- `present`: a library has the stated digest and holds the member.
- `other`: libraries have this ID, and none has the stated digest with this member.
- `absent`: no library of this computer has this ID.
- `unknown`: libraries have this ID, and the variant states no digest.

The program does not compare the text of the variant with its base. A member without `base` gets no `base_state`.

## Private text

`build` stops at these texts in the manifest, in a file name or in a file. `check` lists them in `private`. The message gives the file, the line and the rule, and not the text.

- a path of a home folder, also below a mount point such as `/Volumes/`, or in an address with another scheme than `http`
- a path below `/mnt/` or `/var/log/`, and a server share (`\\server\share`)
- `/root/`, `/private/`, `file:/` and a path with a Windows drive letter
- the path of the project and of your home folder, also in a web address
- an access value, for example a password with its value, a password in a web address or a private key
- an email address, except in the licence text

The word `password` or `token` alone does not stop the build. In a Python file, a variable or a type after such a name is no access value. In each file, a type name such as `string` and a variable such as `${NAME}` are no access value. In a binary file, only the path of the project and of your home folder count. `line` is `null` when only an escape sequence in the manifest holds the text.

A finding can be wrong. For example, `/root/item` can be an XPath. Each finding has a code in `accept` and in the message of `build`. The owner of the library reads the text and gives the code: `library build joints joints.zip --accept CODE`. Repeat `--accept` for each finding. The reply lists the findings in `accepted`, and `unused_codes` names a code without a finding. A code stops to count when the content of its file changes. The path of the project and of your home folder has no code: remove it.

The program does not find these texts: another path of a computer such as `/opt/name`, a server share without a home folder, a home folder in an `http` address, and a drive path in a quoted text that looks like a line break, for example `"see C:\reports"`.

The program finds no name of a person, a project or a client. A contract holds `owner`, `source`, `conditions` and test cases. Read the files of the archive before you share it.

A database (`.sqlite`, `.sqlite3`, `.db`) stays with its owner. `left_out` names it, the manifest keeps its digest, and `check` of the archive gives its members as `absent`. The program does not search a database for private text.

A digest proves equal bytes. It proves no right, no correct content and no origin. The archive has no signature.

## Starter libraries

- `unit-conversion`: a procedure that converts a value to another unit, the table of the units and check cases
- `controlled-language-grammars`: the grammars of controlled sentences and the language definitions that [give their fields and records](controlled-language.md#read-a-sentence-with-a-versioned-language). `kb/grammar.py` reads a definition of an imported library only with `--definition FILE`
- `feature-tolerances`: the skill for tolerances and its scalar comparison
- `software-engineering-knowledge`: the sample of the software engineering knowledge base. A package holds no database, so an installed package gives its members as `absent`

`uv run --offline --no-sync python -B benchmarks/library_manifest.py` in the source checkout shows the states with invented libraries.
