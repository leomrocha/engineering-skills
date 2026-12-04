# Check provenance and scope for the Curzon Street archive

Resource `R-ARCH-SMG-CZNST-ARCHIVE-CONTEXT`, revision 1.

Keep collection-level date range, item access, rights and as-built limitations attached to a Curzon Street drawing search.

Scope: Science Museum Group Curzon Street Station archive catalogue record review

Stage: historical drawing intake

Prerequisites: Pin the parent archive record and identifier CZNST.

Exceptions: Do not infer an individual drawing date from the parent date range. Respect archive access and reproduction terms.

Stop: Do not use catalogue metadata as proof of current engineering adequacy.

Output: Return the archive collection with its exact source scope and rights note.

Acceptance: Collection scope, item count, date range, gaps and rights/access limits are preserved.

1. **check-archive_id** Compare the archive field with the parent collection catalogue and its access/rights note.

   Applies when: Science Museum Group Curzon Street Station archive catalogue record review

   Input: archive id

   Complete when: The parent collection source, date scope and limitations remain explicit.

   Linked step or source: archive_id

2. **check-item_count** Compare the archive field with the parent collection catalogue and its access/rights note.

   Applies when: Science Museum Group Curzon Street Station archive catalogue record review

   Input: item count

   Complete when: The parent collection source, date scope and limitations remain explicit.

   Linked step or source: item_count

3. **check-archive_date_span** Compare the archive field with the parent collection catalogue and its access/rights note.

   Applies when: Science Museum Group Curzon Street Station archive catalogue record review

   Input: archive date span

   Complete when: The parent collection source, date scope and limitations remain explicit.

   Linked step or source: archive_date_span

4. **check-source_context** Compare the archive field with the parent collection catalogue and its access/rights note.

   Applies when: Science Museum Group Curzon Street Station archive catalogue record review

   Input: source context

   Complete when: The parent collection source, date scope and limitations remain explicit.

   Linked step or source: source_context

5. **check-arrangement_limit** Compare the archive field with the parent collection catalogue and its access/rights note.

   Applies when: Science Museum Group Curzon Street Station archive catalogue record review

   Input: arrangement limit

   Complete when: The parent collection source, date scope and limitations remain explicit.

   Linked step or source: arrangement_limit

6. **check-access_rights** Compare the archive field with the parent collection catalogue and its access/rights note.

   Applies when: Science Museum Group Curzon Street Station archive catalogue record review

   Input: access rights

   Complete when: The parent collection source, date scope and limitations remain explicit.

   Linked step or source: access_rights

7. **check-engineering_limit** Compare the archive field with the parent collection catalogue and its access/rights note.

   Applies when: Science Museum Group Curzon Street Station archive catalogue record review

   Input: engineering limit

   Complete when: The parent collection source, date scope and limitations remain explicit.

   Linked step or source: engineering_limit

authority: Science Museum Group is cited for its own archive catalogue metadata.

limits: Transcription check only; not a structural assessment or validation of the historical drawings.

Source: Science Museum Group Collection, Architectural Drawings of Curzon Street Station, Birmingham, Online archive catalogue inspected 2026-12-03; catalogue revision date unknown; parent collection date range 1837–1855, Collection record > Made; maker; description; Details > Extent, Identifier, Access; System of Arrangement; rights. https://collection.sciencemuseumgroup.org.uk/documents/aa110128188/architectural-drawings-of-curzon-street-station-birmingham
