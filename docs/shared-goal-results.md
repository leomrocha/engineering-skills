# Check the result of a shared request

When multiple active goals reference the same prepared request, use the standard [execution commands](harness.md). The worker runs once. Each entry in `shared_goal_summaries` reports the goal ID, revision, current status, checks and targets for this request. A shared invocation leaves the goals active and starts no dependent requests.

For example, two goals can require the same numerical result while one also requires a particular file digest. Both effect checks can pass while the second goal still lists the file target under `remaining`. That list covers this request only. Review each goal separately before claiming completion.

An engineering rejection, a dependency that needs a decision, a restrictive conflict decision or a changed artifact prevents the receipt from satisfying either goal. Inspect the check reason and the target. Resolve the specific decision or produce and verify the required output under existing authority. Continue independent requests that meet their own conditions. Never change an expected value to match an observation.
