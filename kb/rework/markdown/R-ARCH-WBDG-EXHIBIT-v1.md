# Replay the museum space-schedule example

Resource `R-ARCH-WBDG-EXHIBIT`, revision 1.

Replay the museum space-schedule example

Scope: published museum birthday-room example

Stage: pre-design numerical worked example

Prerequisites: Read occupancy in the cited row.

Exceptions: Use only the stated scope. Project policy and jurisdictional requirements need their own sources.

Stop: Check the inputs against the cited row; use a separate project-specific criterion for a different room.

Output: The calculated 700 ft² matches this published example.

Acceptance: The calculated 700 ft² matches this published example.

1. **check-people** Read occupancy in the cited row.

   Applies when: published museum birthday-room example

   Input: people

   Complete when: The example uses 28 people.

   Linked step or source: people

2. **check-area_per_person** Read the published area criterion.

   Applies when: published museum birthday-room example

   Input: area per person

   Complete when: The example uses 25 square feet per person.

   Linked step or source: area_per_person

3. **check-required_area** Calculate assignable area for this room.

   Applies when: published museum birthday-room example

   Input: required area

   Complete when: The calculated area matches the cited 700 square feet.

   Linked step or source: required_area

authority: The owner and designated professionals retain design and approval authority.

source_representation_sha256: d61cdb679cdd134026d34ccf22898edbdc31e7f078a161d6498c30426917551c

source_representation_url: https://legacy.wbdg.org/files/pdfs/archprogramming_exhibit_a.pdf

Source: National Institute of Building Sciences (WBDG), Architectural Programming, Exhibit A: Space Requirements, Publisher copy retrieved 2026-12-03; publication and revision dates unknown, Exhibit A, p. 1, Happy Valley Children’s Museum, row 2.5 Birthday Room. https://legacy.wbdg.org/files/pdfs/archprogramming_exhibit_a.pdf
