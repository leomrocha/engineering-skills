# Authorize one DreamOn correction

`/dreamon implement` and `/dreamon fix` use the same implementation path. A full run may reach that path once per iteration. The implementation path takes an existing proposal from the area's `iteration-N/proposals/P-K.json` folder. The proposal stage prepares a review record. It creates no authorization.

## Record the owner's grant

The owner places `dreamon-authority.json` in the private Engineering Skills state directory for the project. This directory also contains `dreamon.sqlite3`. Use a regular file owned by the current user with mode `0600`. Store a single JSON object with these fields.

| Field | Value |
|---|---|
| `version` | `1` |
| `area` | `engine`, `project`, or `knowledge` |
| `item` | The exact finding item |
| `revision` | The current finding revision from `/dreamon review` |
| `head` | The full current Git commit ID |
| `policy` | The SHA-256 from `harness.dreamon_effect.policy_digest(store)` for the current project and session |
| `expires_at` | The last time before which the grant may authorize a correction, as an ISO 8601 UTC timestamp |
| `automatic` | `true` only when the owner authorizes automatic implementation of this correction |
| `proposal` | Repository-relative path to the saved `P-K.json` |
| `proposal_sha256` | SHA-256 of the proposal JSON file bytes |
| `patch_sha256` | SHA-256 of the sibling `P-K.patch` file bytes |
| `checks` | An object naming four distinct unittest methods from the proposal's test list |

The `checks` object names `failure`, `unaffected`, `counterexample` and `caller`. The `failure` method reproduces the failure before the correction. The `unaffected` and `counterexample` methods protect behavior and must pass before and after the correction. Their sources must exist before implementation and the patch cannot change them. The `caller` method exercises the actual caller of the proposed change. Select that method when reviewing the grant. DreamOn runs all four methods after the correction in the existing sandbox against a disposable copy.

The area setting must also enable automatic implementation for an automatic invocation. A manual invocation can reach the same grant check with continuous operation off. The grant covers one finding revision and one proposal. Updating configuration alone does not grant a Git effect. The bridge supports existing engine and project log issue application and the knowledge proposal application path. A memory finding remains available for review.

## Apply and recover

DreamOn holds the project lock. It verifies the grant, the patch and the scope, runs the existing proposal verification, and checks the grant, policy, Git HEAD and file hashes again before applying the patch. It records the authorized verification in a private receipt under `dreamon-effects/` before invoking the Git effect. The existing apply path commits the authorized file changes and records its result. A reported commit does not record owner acceptance or permission to publish.

When a call stops after the commit, the next call can verify the exact commit against the original receipt and patch. The bridge returns the recorded commit without applying the patch again. If the current Git HEAD or changed files cannot establish the previous effect, DreamOn reports the condition for review. The bridge does not reverse an ambiguous working-tree change. If the sandbox is unavailable, the bridge stops before applying the patch.

DreamOn uses one elapsed-time budget for both sandbox runs. Each test run uses the remaining time or the existing sandbox test limit, whichever is smaller. DreamOn checks the caller's current budget again before writing the effect receipt and applying the patch. Receipt reconciliation can report an earlier commit after the budget runs out.
