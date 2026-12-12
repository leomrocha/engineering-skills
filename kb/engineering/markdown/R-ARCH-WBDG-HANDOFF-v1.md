# Handoff an owner-approved building program to the design team

Resource `R-ARCH-WBDG-HANDOFF`, revision 1.

Handoff an owner-approved building program to the design team

Scope: building program release for design

Stage: program approval to schematic design

Prerequisites: Identify the exact program revision.

Exceptions: Use only the stated scope. Project policy and jurisdictional requirements need their own sources.

Stop: Return unsigned scope for decision; do not treat a committee recommendation as release.

Output: Transfer the approved project scope to the design team; use the commissioning brief and model-identification checks at their respective later stages.

Acceptance: Transfer the approved project scope to the design team; use the commissioning brief and model-identification checks at their respective later stages.

1. **check-program_revision** Identify the exact program revision.

   Applies when: building program release for design

   Input: program revision

   Complete when: The revision is pinned.

   Linked step or source: program_revision

2. **check-authority** Identify the authorized decision maker.

   Applies when: building program release for design

   Input: authority

   Complete when: The decision maker is recorded.

   Linked step or source: authority

3. **check-signed** Confirm approval of this revision by the decision maker.

   Applies when: building program release for design

   Input: signed

   Complete when: The scoped program has owner approval.

   Linked step or source: signed

4. **check-design_handoff** Identify the design handoff record.

   Applies when: building program release for design

   Input: design handoff

   Complete when: The intended design team and issue are identifiable.

   Linked step or source: design_handoff

authority: The owner and designated professionals retain design and approval authority.

source_representation_sha256: 1fc60276f4776ad391bf82269f7e37b1e1f4f2694c2fea80cd193e2efaaae80d

source_representation_url: https://legacy.wbdg.org/design-disciplines/architectural-programming

Source: National Institute of Building Sciences (WBDG), Architectural Programming, Publisher copy retrieved 2026-12-03; publication and revision dates unknown, Description > An Architectural Programming Process > A Six-Step Process > 6) Summarize the Program, decision-maker sign-off and design integration paragraphs. https://legacy.wbdg.org/design-disciplines/architectural-programming
