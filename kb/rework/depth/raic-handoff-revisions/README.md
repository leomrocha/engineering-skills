# Architecture exchange 68 — revision-specific handoff

This exchange extends, rather than duplicates, the existing WBDG-to-RAIC building-program workflow. It uses the already indexed RAIC Chapter 6.2 statement and the WBDG `R-ARCH-WBDG-HANDOFF` resource. New resource: `R-ARCH-RAIC-62-HANDOFF-REVISION`.

## Identified gap

The existing WBDG handoff checks that a program revision, owner authority, signed flag, and handoff record are present. It does not compare the active program revision with the revision identified by the owner approval and the design-team handoff. RAIC CHOP Third Edition Chapter 6.2 says to test the program during schematic design, record design decisions, obtain client sign-off at key milestones, and obtain formal written schematic-design approval before proceeding. It also notes that program details may need to change during design.

## Bounded check

The new protocol compares three values: current program revision, approval revision, and handoff revision. It also checks an explicit owner-approved boolean. A mismatch fails, omitted revision is unknown, conflicting approval observations remain conflict, and a different activity returns NOT_APPLICABLE. This is a local record-consistency check for a Canadian building project. It does not create a universal issue-for-review gate, override contracts, approve design, or establish legal/code compliance. It is not a new source paraphrase; it cites the existing indexed source `ARCH-RAIC-62-SD-READINESS` and links to the WBDG handoff protocol.

Source locator: RAIC, *Canadian Handbook of Practice for Architects*, Third Edition, Chapter 6.2, “Introduction” (program testing and revision), “Design Meetings and Approvals” (record decisions and obtain written approval before proceeding), official page: https://chop.raic.ca/chapter-6.2 .

## Verification

From the installed package root run `python -B kb/rework/run_depth_cases.py --db RESOURCE_DB` (`RESOURCE_DB`: a database file of the old schema that the caller gives). This increment contains six cases. See replay.json for the accepted snapshot and outcomes.
