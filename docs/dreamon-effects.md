# Authorize one DreamOn correction

`/eng_sk_dreamon implement` and `/eng_sk_dreamon fix` use the same implementation path. A full run may reach that path once per iteration. The runner checks that the current investigation identifies a local repair with `status=REVIEW`, `action=REPAIR` and `implementation_candidate=true`. Research, procedure proposals, reuse and transfer each need a separate decision. A local repair grant authorizes none of those actions. The implementation path takes an existing proposal from the area's `iteration-N/proposals/P-K.json` folder. The proposal stage prepares a review record. It creates no authorization.

The runner pins interrupted work separately from newer findings. Keep the reservation revision and the later correction checkpoint separate. A resume checks the original grant, patch, commit parent, content and ancestry. When delivery fails after the receiver might have accepted a result, check the delivery ID at that receiver before retrying. An unknown acknowledgment leaves delivery pending. Never repeat an effect to regenerate a report.

## Trace a direct report to a scoped correction

Use `eng_sk /eng_sk_dreamon capture`, then `eng_sk /eng_sk_dreamon consolidate engine`. Inspect the original record with `eng_sk /eng_sk_dreamon review engine`. Follow [observation review](harness.md#review-a-previous-correction) for each unresolved cause. Supply the tracked component path, requirement, full Git input revision and conditions in the observation scope. Include every constraint that applies. A reviewer’s `PASS` entry alone cannot establish that a check ran.

Consolidate again after the investigation changes. The [observation reader](../harness/dreamon_observations.py) checks the project, actor, session, event, journal revision, log reference and observation index. It looks up the component in the engine map or an existing project target map. Each match carries the finding item, `check` value `log.issue`, explicit `kb` value `null` and the original links. The reader keeps unmatched observations under the parent. Inspect `mapping_gap` or `observation_gaps` to identify a missing input. The reader never treats a reference in a findings file as proof of ownership.

For example, two different direct reports can identify the same failing comparison in the same component, revision and operating conditions. Each can also report a separate defect. DreamOn counts the distinct reports for that comparison, keeps the other defects open and refuses to count a repeated submission twice. The single-target generic rule requires at least two occurrences. A later recurrence can reference a prior commit when the private receipt confirms the earlier scope and checks. A correction claim alone supplies no independent check.

Complete the scoped finding’s investigation with its own `finding_revision`. Include the risk in `investigation.remedy.risk` along with costs, expected gain, counterexample, protected behavior, independent check and recovery. Use the same observation scope. Run `consolidate`, `analyse`, then `propose` for the relevant area. The review record gives the first evidenced cause and compares the remedy with leaving the behavior unchanged. An open proposal cannot reach the Git effect.

Create or identify the authorized correction checkpoint before verifying the proposed patch. Run the [engine proposal procedure](../kb/IMPROVEMENT-LOOP.md#issues-of-the-project-log) through `propose` for this single finding. The patch can change only the named component. The checkpoint must preserve the input tree. All four test sources must already exist and stay outside the patch. Inspect the proposal and obtain a grant for that exact checkpoint. Only `/eng_sk_dreamon implement` or its guarded equivalent can apply or reconcile this journal correction. The lower-level apply commands refuse it. After a successful replay the private receipt identifies the project, observation links, scope, checkpoint, test methods, isolation mechanism, outcomes, reservation where applicable and result commit. DreamOn closes only the corresponding finding.

## Record the owner's grant

The owner places `dreamon-authority.json` in the private Engineering Skills state directory for the project. This directory also contains `dreamon.sqlite3`. Use a regular file owned by the current user with mode `0600`. Store a single JSON object with these fields.

| Field | Value |
|---|---|
| `version` | `1` |
| `area` | `engine`, `project`, or `knowledge` |
| `item` | The exact finding item |
| `revision` | The current finding revision from `/eng_sk_dreamon review` |
| `head` | The full current Git commit ID |
| `policy` | The SHA-256 from `harness.dreamon_effect.policy_digest(store)` for the current project and session |
| `expires_at` | The last time before which the grant may authorize a correction, as an ISO 8601 UTC timestamp |
| `automatic` | `true` only when the owner authorizes automatic implementation of this correction |
| `proposal` | Repository-relative path to the saved `P-K.json` |
| `proposal_sha256` | SHA-256 of the proposal JSON file bytes |
| `patch_sha256` | SHA-256 of the sibling `P-K.patch` file bytes |
| `checks` | An object naming four distinct unittest methods from the proposal's test list |

The `checks` object names `failure`, `unaffected`, `counterexample` and `caller`. The `failure` method reproduces the failure before the correction. The `unaffected` and `counterexample` methods protect behavior and must pass before and after the correction. Their sources must exist before implementation and the patch cannot change them. The `caller` method exercises the actual caller of the proposed change. Review the test body to verify that it calls the normal entry point. For example, a controller test calls the controller and checks the resulting stop signal at the limit. The method name alone cannot establish that coverage. DreamOn rejects a class name or an alias of another check such as two references to one test with and without the `tests.` prefix. DreamOn runs all four methods after the correction in the existing sandbox against a disposable copy.

An automatic invocation requires permission for both automatic full runs and automatic implementation in the selected area. A manual invocation can reach the same grant check with continuous operation off. The grant covers one finding revision and one proposal. Updating configuration alone does not grant a Git effect. The bridge supports existing engine and project log issue application and the knowledge proposal application path. A memory finding remains available for review.

## Apply and recover

DreamOn holds the project lock. It verifies the grant, the patch and the scope, runs the existing proposal verification, and checks the grant, policy, Git HEAD and file hashes again before applying the patch. It records the authorized verification in a private receipt under `dreamon-effects/` before invoking the Git effect. The existing apply path commits the authorized file changes and records its result. A reported commit does not record owner acceptance or permission to publish.

The runner checks for a private receipt before it selects new work. Receipt presence only signals a possible interruption. DreamOn compares the project, finding revision, scope, reservation, sandbox and check results with the stored record. For a completed receipt it also checks that the correction commit follows the exact checkpoint and belongs to the current Git history. Later commits can change the component. The earlier receipt establishes the historical correction only.

When a call stops before the commit, retry `/eng_sk_dreamon implement` for the same area with current authority. The owner can renew the expiry, policy and permission for automatic use. DreamOn checks those fields again and refuses a different proposal, patch, checkpoint or set of test methods. An early receipt without sandbox proof permits a fresh verification from the unchanged checkpoint only.

When a call stops after the commit, the next call can verify the exact commit against the original receipt and patch. The bridge can report the earlier commit even after the grant expires. It never repeats that commit. If a receipt lacks valid evidence, preserve the files and compare the private receipt, original proposal and Git history before retrying. Independent review remains available. If the current Git HEAD or changed files cannot establish the previous effect, DreamOn reports the condition for review. The bridge does not reverse an ambiguous working-tree change. If the sandbox is unavailable, the bridge stops before applying the patch.

DreamOn uses one elapsed-time budget for both sandbox runs. Each test run uses the remaining time or the existing sandbox test limit, whichever is smaller. DreamOn checks the caller's current budget again before writing the effect receipt and applying the patch. Receipt reconciliation can report an earlier commit after the budget runs out.

### Challenge an assisted fix

Set `requires_agent_review` on the remedy to request a counterexample from the current agent. The response must match the reviewed counterexample and the authorized check. DreamOn replays that check before committing. Setting `independent_agent_required` also requires review. This build cannot attest a separate host agent, so it holds that effect even when the current agent answers. Neither assistance nor a reply grants permission to apply a fix.

## Review an investigation assignment

Run `eng_sk /eng_sk_dreamon review` to read `pending_assignments` for the current authorized receiver. Each entry gives the finding and gap revisions, the applicable decision, the question, evidence locators and their locator digests, and the original delivery receipt. Return an advisory worker response through `eng_sk record` in the `dreamon_advice` envelope. Version 1 requires the original assignment and receipt. The receiver checks the current authorized scope again. It reports whether an earlier response still applies and preserves its original receipt.

A later investigation records when it reads the matching advisory response. A separate evidence check establishes the effect of using the advice. A display, acknowledgment or worker return carries no authority to implement a change. A completed milestone can reopen its saved report by the original receipt. Its historical receipt preserves the earlier dispatch bytes.

```mermaid
flowchart LR
    A["Current DreamOn review"] --> B["Scoped assignment receipt"]
    B --> C["Operator records the worker response"]
    C --> D["Investigation checks the current receipt"]
    D --> E["Independent evidence check"]
```
