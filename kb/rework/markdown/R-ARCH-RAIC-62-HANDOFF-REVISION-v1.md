# Check a revision-specific building-program handoff

Resource `R-ARCH-RAIC-62-HANDOFF-REVISION`, revision 1.

Check whether a building-program handoff carries the same current program revision that the owner approved.

Scope: Canadian building-project program-to-design handoff with revision-specific owner approval

Stage: schematic design approval and design-team handoff

Prerequisites: Identify the current functional-program revision and the scoped handoff activity.

Exceptions: Use only for a Canadian building project's program-to-schematic-design/design-development record handoff. Use project contract and jurisdictional authorities for gate terms and legal requirements.

Stop: Do not treat a prior revision's approval as approval of a changed program.

Output: Transfer the current owner-approved program revision to the design team, or return mismatch to the owner.

Acceptance: Transfer the current owner-approved program revision to schematic design or design development, with the approval pinned to the same revision.

1. **check-current-program** Identify the current functional-program revision.

   Applies when: Canadian building-project program-to-design handoff with revision-specific owner approval

   Input: current_program_revision

   Complete when: The active program revision is pinned.

   Linked step or source: current_program_revision

2. **check-owner-approval** Identify the program revision covered by written owner approval.

   Applies when: Canadian building-project program-to-design handoff with revision-specific owner approval

   Input: approval_program_revision

   Complete when: Approval is for the same revision as the current program.

   Linked step or source: approval_revision_match

3. **check-handoff-revision** Identify the revision sent in the design handoff.

   Applies when: Canadian building-project program-to-design handoff with revision-specific owner approval

   Input: handoff_program_revision

   Complete when: The handoff transfers the same program revision that was approved.

   Linked step or source: handoff_revision_match

4. **check-approval** Confirm that written owner approval exists.

   Applies when: Canadian building-project program-to-design handoff with revision-specific owner approval

   Input: owner_approved

   Complete when: The current revision is approved by the recorded owner decision.

   Linked step or source: owner_approved

authority: RAIC professional guidance supports milestone sign-off and formal written approval before proceeding. The owner retains approval authority.

limits: The equality checks are a local record-consistency check derived from the handbook workflow. They do not grant design approval, interpret a contract, verify the quality of the program, or determine statutory compliance. WBDG programming does not define a universal issue-for-review gate.

Source: Royal Architectural Institute of Canada (RAIC), Canadian Handbook of Practice for Architects, Chapter 6.2 Schematic Design, Canadian Handbook of Practice for Architects, Third Edition; web chapters observed 2026-12-03; print publication date not independently pinned, 6.2 > Introduction; 6.2 > Predesign Phase Information; 6.2 > Design Meetings and Approvals. https://chop.raic.ca/chapter-6.2
