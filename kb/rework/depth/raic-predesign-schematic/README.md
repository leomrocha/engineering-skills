# Exchange 64 — RAIC building predesign and schematic design

This is a staged corpus exchange, not a published database or release. It adds two RAIC professional-guidance source records, two protocol resources, and seven synthetic evaluation cases. It preserves the existing WBDG building-programming resources as linked workflow context.

## Source pins

- RAIC, *Canadian Handbook of Practice for Architects*, Chapter 6.1, “Predesign,” official chapter page: https://chop.raic.ca/chapter-6.1 . Locators: “Business Cases > Business Case Elements” and “Feasibility Studies.” The case review checks background, benefits, alternatives (including a do-nothing option where considered), cost basis distinct from the owner budget, gap, risks, and next steps. It does not choose the option for the owner.
- Same handbook, Chapter 6.2, “Schematic Design,” official chapter page: https://chop.raic.ca/chapter-6.2 . Locators: “Introduction,” “Predesign Phase Information,” and “Design Meetings and Approvals.” The checklist checks a pinned functional-program revision, site/planning basis, assumptions, meeting record, current-program disposition, and milestone sign-off. It does not certify the design or determine legal compliance.
- Edition pin for both: Third Edition; official web chapter pages observed 2026-12-03. A print publication date and page-number correspondence were not independently pinned. The stored records use section headings, not fabricated page numbers. RAIC rights notice applies; this exchange stores paraphrase only and no publisher page bytes.

## Files and identifiers

- `seed.json`: `ARCH-RAIC-61-FEASIBILITY`, `ARCH-RAIC-62-SD-READINESS`.
- `resources.jsonl`: `R-ARCH-RAIC-61-FEASIBILITY`, `R-ARCH-RAIC-62-SD-READINESS`.
- `cases.jsonl`: seven synthetic tests covering PASS, FAIL, UNKNOWN and NOT_APPLICABLE.
- WBDG links remain stable: `R-ARCH-WBDG-BRIEF`, `R-ARCH-WBDG-SITE`, `R-ARCH-WBDG-BUDGET`, and `R-ARCH-WBDG-HANDOFF`.
- `worklist.jsonl`: source-locator and coverage disposition.

## Verification

The shipped cases and per-snapshot results are in cases.jsonl and replay.json. From the package root, run `python -B kb/rework/run_depth_cases.py --db RESOURCE_DB` (`RESOURCE_DB`: a database file of the old schema that the caller gives) for the cumulative offline replay.
