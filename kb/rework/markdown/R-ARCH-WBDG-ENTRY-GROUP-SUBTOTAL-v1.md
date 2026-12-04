# Review the museum entry-group space subtotal

Resource `R-ARCH-WBDG-ENTRY-GROUP-SUBTOTAL`, revision 1.

The five entry-group rows subtotal to 1,200 net assignable square feet in the required-area column. Existing areas describe a different condition.

Scope: replaying the published museum entry-group subtotal in Exhibit A

Stage: pre-design numerical worked example

Prerequisites: Identify the published exhibit and group 1.0.

Exceptions: Only this published schedule is in scope.

Stop: Stop if the group, column or unit is unknown.

Output: Finding about the reported subtotal and its basis.

Acceptance: The column and reported subtotal match the printed exhibit.

1. **check-column** Select the required-area column for the five entry-group rows.

   Applies when: replaying the published museum entry-group subtotal in Exhibit A

   Input: column

   Complete when: Matches the identified column or reported value for this group.

   Linked step or source: column

2. **check-subtotal** Sum the five required areas and compare the result with the independently printed 1,200 ft² subtotal.

   Applies when: replaying the published museum entry-group subtotal in Exhibit A

   Input: vestibule, lobby, admissions, store, store_storage

   Complete when: Matches the identified column or reported value for this group.

   Linked step or source: subtotal

authority: The owner and designated professionals retain design and approval authority.

source_representation_sha256: d61cdb679cdd134026d34ccf22898edbdc31e7f078a161d6498c30426917551c

source_representation_url: https://legacy.wbdg.org/files/pdfs/archprogramming_exhibit_a.pdf

Source: National Institute of Building Sciences (WBDG), Architectural Programming, Exhibit A: Space Requirements, Publisher copy retrieved 2026-12-03; publication and revision dates unknown, Exhibit A, p. 1, Happy Valley Children’s Museum, rows 1.1–1.5 and group 1.0 subtotal. https://legacy.wbdg.org/files/pdfs/archprogramming_exhibit_a.pdf
