# Decide whether the space program needs budget reconciliation

Resource `R-ARCH-WBDG-BUDGET`, revision 1.

Decide whether the space program needs budget reconciliation

Scope: whole-building program cost reconciliation

Stage: pre-design quantity and budget review

Prerequisites: Identify the total project cost basis.

Exceptions: Use only the stated scope. Project policy and jurisdictional requirements need their own sources.

Stop: Return the deficit to the owner to reduce or defer space, revise cost per area, or combine changes.

Output: Carry the reconciled quantities and cost basis into the program summary.

Acceptance: Carry the reconciled quantities and cost basis into the program summary.

1. **check-cost_basis** Identify the total project cost basis.

   Applies when: whole-building program cost reconciliation

   Input: cost basis

   Complete when: A complete cost basis is referenced.

   Linked step or source: cost_basis

2. **check-budget_basis** Identify available project funding.

   Applies when: whole-building program cost reconciliation

   Input: budget basis

   Complete when: A funding record is referenced.

   Linked step or source: budget_basis

3. **check-budget_less_estimate** Read the documented difference between budget and total estimate in common currency.

   Applies when: whole-building program cost reconciliation

   Input: budget less estimate

   Complete when: The reported budget minus estimate is at least zero.

   Linked step or source: budget_less_estimate

authority: The owner and designated professionals retain design and approval authority.

source_representation_sha256: 1fc60276f4776ad391bf82269f7e37b1e1f4f2694c2fea80cd193e2efaaae80d

source_representation_url: https://legacy.wbdg.org/design-disciplines/architectural-programming

Source: National Institute of Building Sciences (WBDG), Architectural Programming, Publisher copy retrieved 2026-12-03; publication and revision dates unknown, Description > An Architectural Programming Process > A Six-Step Process > 5) Determine Quantitative Requirements, final paragraph on budget reconciliation. https://legacy.wbdg.org/design-disciplines/architectural-programming
