# Check that a reconstructed trace uses the requested element revision

Resource `R-SPEC-41-PIN`, revision 1.

Check that a reconstructed trace uses the requested element revision

Scope: historical managed-element trace replay

Stage: historical managed-element trace replay

Prerequisites: Review resolved revision for this case.

Exceptions: Based on the prior indexed paragraph. Direct publisher PDF reread returned HTTP 403; no new clause was imported.

Stop: Retrieve the requested revision rather than substituting the latest.

Output: Report the pinned revision and historical status.

Acceptance: Report the pinned revision and historical status.

1. **item-resolved_revision** Review resolved revision for this case.

   Applies when: historical managed-element trace replay

   Input: resolved revision

   Complete when: resolved revision agrees with requested revision.

   Linked step or source: resolved_revision

2. **item-historical_status** Review historical status for this case.

   Applies when: historical managed-element trace replay

   Input: historical status

   Complete when: Record identifies historical status.

   Linked step or source: historical_status

interpretation: Use the recorded version and status for reconstructing a managed element and its relationships. Local replay compares the requested and retrieved element revisions.

source_representation_url: https://projectdelivery.gov.uk/download/66847/?tmstv=1756584452

Source: UK Government Project Delivery, GovS 002: Project delivery, Version 2.1, 7.8 Traceability management, p. 32. https://projectdelivery.gov.uk/download/66847/?tmstv=1756584452
