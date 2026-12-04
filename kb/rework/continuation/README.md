# Continuing the three handbook reviews

The prior-heading-audit.jsonl file preserves the starting inventory from Engineering Skills 0.5.2. Each entry identifies one inventoried heading. A prior executable case establishes that one decision works. Its existence does not establish the coverage of every paragraph, table, figure or exception under that heading. A null complete_section_verified field means a whole-section determination has not been made.

| Edition | Prior headings | Headings with at least one prior executable decision | Other inventoried headings |
|---|---:|---:|---:|
| NASA/SP-2016-6105 Rev. 2 | 112 | 69 | 43 |
| ESA PSS-05-03 Issue 1 Revision 1 | 76 | 44 | 32 |
| ESA PSS-05-04 Issue 1 Revision 1 | 89 | 50 | 39 |

The three official files were accessible in the authorized working copy and matched the digests in source-use.jsonl. Access to the PDF and permission to reproduce its contents are tracked separately. Distributed Markdown contains original paraphrases, scoped questions and source locators. The ESA status sheets identify ESA copyright. Private PDF caches are excluded.

The NASA denominator above is a bookmark count. Some bookmarks point to the separate Expanded Guidance companion; two appendices are reserved. The ESA denominators cover the inventoried chapter and appendix headings of the historical BSSC guides. Each new review must identify separately the units examined, the decisions encoded, the outcomes actually tested, and the remaining unreviewed content.

## Review through NASA detail 12 and ESA 13

The [ESA heading ledger](esa-heading-progress.jsonl) distinguishes bounded decisions from explanatory resources. Both guides have six chapters. For PSS-05-03, 62 of 66 substantive headings have a bounded decision and four have contextual guidance. For PSS-05-04, the corresponding counts are 58 of 79 and 21. Twenty further entries across the guides are reference or navigation. The audits of 13 captions, both document outlines, 42 historical practice identifiers, 61 tool-selection criteria and both trace forms use different denominators. The procedures do not establish a project's compliance with those practices.

The [NASA process-occurrence ledger](../depth/nasa-detail-12/source-coverage/process-occurrences.jsonl) maps 166 physical heading occurrences across the 17 processes. Of those, 141 have a direct tested decision in this continuation. The other 25 introduce or group material with subordinate resources. The printed number alone is ambiguous for two configuration management headings on page 174. Use the number, title and page together. The handbook has six chapters and 20 appendix identifiers. The [appendix ledger](../depth/nasa-detail-12/source-coverage/appendices.jsonl) distinguishes the printed appendices, material removed to other guidance, and reserved letters.

The [NASA publication index](../depth/nasa-detail-12/source-coverage/published-index.jsonl) records 99 figures, tables and boxes and their remaining item-level limits. At detail 12, 28 had direct caption-linked resources. The [guidance register](../depth/nasa-detail-12/source-coverage/guidance-headings.jsonl) identifies 18 guidance roots requiring separate disposition. These denominators measure named objects; they do not measure complete coverage of unnamed narrative, table cells or every condition.

Three of three pinned PDFs were accessible. Both ESA guides have explicit copyright notices. All three are used here through original paraphrases, source links and reproducible examples. The package redistributes zero publisher PDFs.

## Subsequent handbook increments

1. NASA's later caption review pins all 99 published captions. Reviewers checked 71 new navigation links. Informative diagrams remain contextual unless the cited passage supports a tested decision. Revision 2 of each of the 17 process maps links one documented input and one output. Earlier map revisions retain their original links.

2. The 18 NASA guidance headings comprise one in-manual treatment, 16 referrals to Expanded Guidance and one referral to two risk handbooks. These external works have separate publication identities. See the [locator register](../depth/nasa-caption-13/guidance-register.jsonl).

3. The [ordered C.4 checklist](../markdown/R-SEH-NTRS-C4-ORDERED-v1.md) covers 53 individual questions in 13 groups. Each has a versioned resource and printed-page anchor. Selecting a question or answering one leaves the overall engineering disposition open. The author of the original handbook supplies the questions; project reviewers supply their observations.

4. The [ESA chapter 2–6 range census](../depth/esa-14/range-counts.json) contains 400 page-layout ranges for the requirements guide and 680 for the design guide. Text, graphics, headings and paragraphs spanning pages yield different kinds of ranges. A count of inspected ranges is not a count of independent executable rules.

5. The requirements guide's reviewed paragraph summaries are searchable by exact ID and BM25. The [navigation receipt](../depth/esa-sr-passages/sr-passage-navigation.json) records 180 exact hits and 155 pinned links to previously encoded resources. The other entries provide source context. Each passage result carries an exact page/line locator and the official PDF representation.

6. The [complete ESA chapter 2–6 audit](esa-assertion-cycle-receipt.json) accounts for all 1,080 named page-layout ranges. Across both guides the reviewers recorded 496 judgments and navigation entries and tested 40 additional scoped resources. The database now also indexes 180 requirements-guide passage summaries and 123 architectural-design passage summaries. All 303 were found by exact ID through MCP. Of these, 272 have a separately verified link to a related resource revision; the rest provide contextual explanations. The historical section-number and arithmetic discrepancies documented across individual increments remain source-specific.

7. The NASA [layout inventory](nasa-layout-counts.json) identifies 1,888 nonblank text ranges on 355 of the 356 NTRS PDF pages. It preserves page and line coordinates and a hash of each range without reproducing the publisher text. The number of scanned ranges is independent of the process and appendix decision counts.

8. The [ESA edition page crosswalk](../depth/esa-22/edition-page-crosswalk.jsonl) accounts for 72 physical pages in PSS-05-03 and 86 in PSS-05-04. It identifies blank pages, navigation, explanatory and operative material, and cited external works. Eighty-one abbreviation expansions and 57 bibliography entries are individually searchable and retain the guide edition. Their source roles restrict their use to terminology and bibliographic navigation.

9. The NASA main-text review covers all 851 layout ranges on printed pages 1–201, in order. The reviewers grouped them into 338 original summaries. Of these, 336 now have individually searchable paragraph records; two chapter-heading entries are kept as navigation. A local MCP replay checked exact discovery for all 336 and confirmed links on 259 to independently versioned resources. The [physical audit](main-physical-audit.json) verifies the line ranges against the official representation. Coverage of a linked decision applies to the aspect named in that resource.

10. The physical NASA count is 166 process-heading occurrences but only 164 distinct printed numbers. Use the page and title when replaying the two ambiguous numbers. Appendix C.4 has a complete ordered question inventory and linked Markdown; Appendix D and E have published matrix examples and distinct phase-timing footnotes; Appendix I has an 82-heading outline ledger and method routes that retain article level and verification versus validation.

11. The [whole-edition audit](whole-nasa-range-audit.json) verifies 1,888 distinct nonblank ranges across 355 text-bearing PDF pages and records zero unmatched ranges. The cover is the remaining physical page. In front matter and appendices, 83 passage groups account for 1,037 ranges. Of these groups, 79 are searchable summaries, four are navigation entries, and 40 versioned links were replayed. This audit measures reviewed text coverage. Resource-specific checks identify the narrower set of decisions an installed skill can evaluate.

12. Appendix G's readiness example and Appendix J's mass-margin, power-margin, and review-action reporting checks have [16 fixture outcomes](../depth/nasa-back-checks/verified-results.json). Each was reproduced twice. The readiness result bounds the cited example. Its decision owner assesses the integrated system.

13. The [NASA terminology ledger](../depth/nasa-ab-terms/term-ledger.jsonl) distinguishes 187 Appendix A acronym rows and 239 Appendix B glossary rows. The two Product Realization definitions retain separate printed pages. Nine acronyms have multiple expansions in this edition. The [lookup receipt](../depth/nasa-ab-terms/lookup-results.json) records lookup by exact alias and source locator. These entries supply descriptions. They carry no executable acceptance criteria.

14. The [Appendix T operations checks](../depth/nasa-t-operations/replay.json) cite the 2016 handbook, printed page 310, sections T.3.3.5–6. The checks cover the configuration used during the readiness exercise, coordination of planned service downtime, and participation of regular users in review of a mandatory technical-data change. The documentation fixtures check all three with recorded evidence, a discrepancy, missing information, and an outside-scope case.

15. The [Appendix H checks](../depth/nasa-h-integration/results.json) cover eight integration-plan questions. The installed H.3 case derives an expected part count from the two trays and the parts per tray in a synthetic bill of materials. The project record supplies these numbers. The handbook supplies the planning question.

16. Three [ESA software interface examples](../depth/esa-interface-examples/results.json) distinguish the information exchanged, the protocol named, and a reporting interval specified in one example. PSS-05-03 Issue 1 Revision 1 §2.4.3 gives the examples on printed page 12, official ESAC PDF page 18. A different numeric interval in seconds fails that example. An unsupported unit returns UNKNOWN. The examples do not prescribe a protocol or reporting interval for other projects.

17. The [Table J-1 cell ledger](../depth/nasa-j-maturity/cell-inventory.jsonl) covers 21 logical content rows and ten review columns on printed pages 280–282. It records 126 explicit maturity labels, 54 blank cells, and 30 conditional entries. Nine selected readings have [36 fixture outcomes](../depth/nasa-j-maturity/results.json). The initial inventory left 201 cells awaiting review. The table describes the handbook example.

18. A regression test in the legacy knowledge search found that the new NASA glossary alias for “verification” hid the FHWA verification-method record. The corrected search returns the alias first, then the other text matches without duplicates. Lookup by an exact record ID retains its original behavior.

19. The [Appendix J scope queue](nasa-j-scope-queue.jsonl) identifies 183 cells awaiting scope review after the 0.5.16 pass and keeps earlier source readings pinned. The printed value, row, column and page remain visible. Reading checks verify transcription. Project checks have a separate disposition.

20. The [ESA grouping review](../depth/esa-ad-grouping/scope-audit.md) and [language selection checks](../depth/esa-ad-language/results.json) use PSS-05-04 Issue 1 Revision 1, §§2.4.4–2.4.5. They cover work allocation and integration, compiler-extension trade-offs, and the implications of a mixed-language or constrained toolchain. Their scope is a historical software design review.

21. The building architecture [subtotal replay](../depth/wbdg-entry-subtotal/results.json) adds the five required-area entries in WBDG Exhibit A, page 1, group 1.0. The reviewer selects the required-area column, sums same-unit rows, and compares the result with the published subtotal. Matching the subtotal alone does not verify each input independently. This is a published worked example, and the result supplies no project design limit.

22. The [Case 950FF replay](../depth/energyplus-950ff/results.json) distinguishes a reported simulation minimum from the comparison-program interval. The recorded minimum of −20.3 °C falls 0.1 °C below the lower end of that interval. A pass reproduces the historical report under its stated conditions. A field observation requires a separately applicable comparison.

23. Original cohort 01 links ECSS-GEN to the [six matrix marking interpretations](../depth/ecss-legend/results.json), including the previously issued [lower-product case](../depth/ecss-lower-product/results.json). The six mark classes on page 39 are accounted for. Interpreting a marking does not establish project adoption or close a tailoring decision. Table 7-2 requirement-by-product rows require their own scope review.

24. Original cohort 01 also links ECSS-VCD to a [supplier/customer re-verification review](../depth/ecss-reverification/results.json). The 2018 standard, §5.4.3(a)(2), concerns agreement about the extent after unplanned disassembly or demating. This check covers one numbered item; it does not establish coverage of every clause or demonstrate that any physical test occurred.

25. The [original cohort increment ledger](original-cohort-increment-ledger.jsonl) traces every new tested ECSS passage to its edition, original passage IDs, resource revision, and test cases. In §5.4.4.1(b,c,e) and §5.4.4.2(a) the reviewer distinguishes database updates, intermediate board requests, final issue submission, and access to supporting evidence. The time windows come from the applicable customer agreement and Verification Plan. A fixture supplies the observed project facts.

26. The numbered source inventory and original section ledger remain available under [checkpoint coverage](../checkpoint-coverage.md). These record the initial passage or reference and known access limits. In particular, the initial ISO entry supplies public scope and edition only; it provides no clause text. The ECSS matrix checks cover its six legend classes. Requirement-by-product cells in Table 7-2 and neighboring clauses without individual reviewed records remain outside this increment.

27. The [ESA facility case](../depth/esa-cdf-shared-change/results.json) checks whether the team identified an effect across disciplines after a parameter changed and assessed that effect together. Its 2003 source describes ESA practice. An owner deciding whether to adopt or approve a change remains a separate project decision.

28. Table 7-2 of ECSS-E-ST-10C Rev.1 occupies printed pages 40–51. The [independent layout audit](table72-layout-audit.json) and the [row inventory](../depth/ecss-matrix-equipment/table-7-2-index.jsonl) count 100 numbered requirement rows and 14 annex rows across nine product columns. Two of the 1,026 positions have no visible mark. Both are on page 42, row 5.2.3.7a. The ground support equipment column on the same row has a visible dash. [Blank-cell review](table72-blank-cells.md).

29. Use the installed address lookup to retrieve a page and any tested resource revisions:
```sh
python -B kb/table72.py '5.2.2a' 'space segment equipment'
python -B kb/table72.py 'Annex P' 'space system'
```
In 0.5.12, ten versioned resources covered eight distinct addresses. Two separate subitems share row 5.2.2a's space-equipment cell. Row 5.2.1b has both an ordinary-applicability path and an exception path for the same equipment cell. One of the eight addresses supplies a tested clarification route for a blank. At that checkpoint 1,018 addresses lacked a review resource. Version 0.5.16 has 17 addressed cells and 1,009 without a pinned review. Project adoption and tailoring remain with the authorized owner.

30. FAA AC 20-174 §3(b), page 2, supports the [development assurance proposal review](../depth/faa-assurance-rationale/results.json). The test checks for both proposed levels and their justification; its result cannot establish FAA concurrence. The source is the public advisory circular. The referenced SAE standard is outside the distributed corpus.

31. The IASA dossier example checks classification of a specific operating regulation under the second oversight element, as distinct from primary legislation. The scope is national civil aviation oversight. An aircraft design review is outside this scope. [FAA source](https://www.faa.gov/about/initiatives/iasa).

32. FHWA’s ITS requirements review distinguishes assigning a method during authoring from the later human judgment about whether the wording allows verification. A populated link records a relationship. The reviewer assesses that relationship and the stakeholder assesses whether the linked requirements cover the whole need. The selected inspection method belongs to one synthetic example. [FHWA §3.3.6, Document Requirements and Table 5](https://ops.fhwa.dot.gov/seits/sections/section3/3_3_6.html)

33. In an NBI documentation review, an absent B.IE.12 field leaves equipment use unknown until the event record supports the omission. The check concerns the reporting field. [FHWA-HIF-22-017, §6.2, printed p. 234](https://rosap.ntl.bts.gov/view/dot/62664/dot_62664_DS1.pdf)

34. The ECSS source-use ledger pins the handbook publication-status correction and the date of the first standard to the 2017 edition. [ECSS change log, PDF p. 3](https://ecss.nl/wp-content/uploads/2017/02/ECSS-E-ST-10C-Rev.1%2815February2017%29.pdf#page=3)

35. NASA acceptance-record reviewers can compare the resolved assembly identifiers when both records use the same identifier scheme. The review makes a finding about one record link. [NASA-STD-8739.4A Change 4, §18.2.5, p. 75](https://standards.nasa.gov/sites/default/files/standards/NASA/A/4/nasa-std-87394a_w_change_4_0.pdf)

36. The OSHA example classifies timely corrective action completion and past injury counts for a program dashboard. [OSHA 3885, Program Evaluation and Improvement, action item 1, pp. 27–28](https://www.osha.gov/sites/default/files/publications/OSHA3885.pdf)

37. The DOE example reviews the organization's documented basis for a revision trigger. [DOE-STD-1073-2016, §5.3, p. 5-3](https://www.energy.gov/sites/default/files/2026-04/DOE-STD-1073-2016.pdf)

38. The historical ethics review preserves the Board and minority conclusions on question 2 with separate attribution. [NSPE BER Case 94-12, pp. 4–5](https://www.nspe.org/sites/default/files/Ber94-12app.pdf)

39. The four source receipts record the edition, exact passage, publisher digest, scope limitation and number of cases. The separate GovS access receipt records the edition notice and the failed routes to the clause text. [Reviewed passages](priority-38-42-receipts.jsonl) · [GovS access receipt](govs-access-0514.json)

40. [Checkpoint depth by edition](checkpoint-depth.md) separates tested decision procedures from reference navigation, with an explicit count for each original checkpoint. [Machine-readable counts](checkpoint-depth.json) include the edition IDs, tested resource versions and identified access restrictions.

41. The publisher's [GovS 002 HTML edition](https://projectdelivery.gov.uk/library-products/government-functional-standard-govs-002-project-delivery/) supports a fresh check of §§7.8 and 8.3. [The new representation receipt](govs-html-0515.json) supplements the previous PDF access record. [DBpedia acquisition status](dbpedia-access-0515.md) retains the limits on verification of the pinned representation.
