# Knowledge-base graph, media metadata and source identity findings

Observation date: 2026-12-16. Assignment: inspect the existing graph, node UI, API, tests, multimedia ingestion and reference model; research graph interaction, dense rendering, media references and record-named sources. No database scans, media acquisition, installation, code edits or tests ran. Evidence status: local source and test inspection plus primary-source web research.

## Findings from the repository

### Graph, node UI and API

`kb/ui/app.js` builds a graph from the `matches`, `linked` and `links` in an API reply (`openResult`, lines 250–273). The interface draws an SVG from stored directed record links, positions nodes by depth, preserves positions when a branch expands, supports pan and zoom, and uses keyboard-accessible node and edge targets (`graph`, lines 387–590). `initViewport` sets depth to 1 (`app.js:283–288`). The user can increase depth and use `Expand branch` for outgoing links beyond the displayed depth (`app.js:547–578`). Clicking a node selects its record and pushes the former graph state, camera, positions and scroll positions onto an in-memory trail; `Back` restores that state (`app.js:290–303, 315–325`). `Open as origin` changes the root (`app.js:575–578`). Exact reads can fetch a resource, statement, passage or fact when expansion omitted its record (`app.js:596–626`). Search and record calls pass through the local `/api/call` route, which validates the tool, dispatches through the catalog and records request/reply events (`kb/local_ui.py:128–164`).

`tests/test_local_ui.py:118–131` checks five initial graph nodes, node selection, one extra depth and back navigation for the NASA fixture. Lines 160–169 check three nodes at depth 1, five at the next depth, stable positions for prior nodes, selecting a node and restoring the previous reader. These tests establish current fixture behavior, not a random start, depth-2 default, persistent graph history or a click-to-expand interaction.

### Source, reference and ingestion schema

`kb/schema.sql:1–14` separates `source_document`, `document_edition`, `document_section`, `source_statement` and `acquisition_receipt`. An edition has a revision label and URL; a section has a locator; an acquisition receipt records URL, SHA-256, byte count, content type and retrieval time. `kb/source_representation.sql:1–10` records a representation per edition, URL and SHA-256 with bytes, MIME content type and retrieval timestamp. `kb/ontology.sql:32–55` permits a meaning to cite either an extracted `passage_id` or a reference tuple of title, URI, edition and locator. This supports reference-only citation metadata without storing cited media bytes.

`kb/EXTRACT.md` documents current ingestion scope. Docling extracts text documents, image documents and PDFs; structured sources use separate readers (`kb/EXTRACT.md:3, 66–88`). A PDF manifest records page count, page sizes, outline and document information (`kb/EXTRACT.md:75–82`). `PictureItem` records page number and bounding box provenance but carries no extracted image file (`kb/EXTRACT.md:66–72`). The UI already renders PDF page links from locators matching `PDF p. N` (`kb/ui/app.js:28–39`); `tests/test_local_ui.py:147–154` checks a `#page=152` URL and source representation digest. Current local code therefore has source provenance and PDF page navigation, but the inspected schema has no media-specific duration, transcript, time-fragment, media thumbnail, image-region or codec fields.

`kb/external_sources.py:8–11, 70–105` names local Wikipedia and DBpedia editions, records `edition`, `source_url` and `attribution`, and parses registered local MediaWiki XML exports and N-Triples. `wikipedia_records` retains page title, page ID, revision ID and revision timestamp (`external_sources.py:42–64`). `tests/test_external_sources.py:14–78` checks those readers, deleted-text handling, continuation cursors, errors and partial DBpedia responses. The inspected provider model does not name Wikimedia Commons or Wikidata records.

## Integration propositions

### Graph interaction and history

Proposition: initialize the displayed depth at 2, preserving the existing depth control. Keep `Expand branch` as an explicit action to fetch or expose an additional selected-node neighborhood; do not make a normal node click silently replace the root. Clicking a node should select it in place, show its metadata, and offer `Expand branch` and `Open as origin`. Preserve existing node positions and camera while adding nodes. Add a random-start action only after the user selects a source collection or record type; display the selected record as the named origin so the result remains reproducible. The current API is query-driven and returns no general random-record operation, so a random start requires a separately specified deterministic or sampled API behavior.

Proposition: keep a session trail containing graph origin, selected node, query/source scope, depth, camera and expanded-node IDs. The UI already stores node-selection history in memory, and it can restore a previous search. Persistent history would need a stored graph-query identity and stable record IDs; a node trail alone cannot recreate a graph after the API data changes. Keep graph-history entries distinct from the existing MCP request history.

Connected Papers describes similarity neighborhoods, not citation trees: it analyzes about 50,000 papers, selects a few dozen with strong connections, uses co-citation and bibliographic coupling, positions them with a force-directed layout, and highlights shortest paths to the origin. Its official product page exposes seed-paper lookup and Prior Works and Derivative Works views. Its 2020 launch description says a user selects a paper, previews it in a side panel, then presses `Build a graph` to make that paper a new origin in a graph created in the background. The official product sources document seed search and new-origin construction; they do not document a random start or a depth-2 click-to-expand default. These are local design propositions, not Connected Papers feature claims.

### Dense graph rendering

Proposition: retain SVG while graphs remain small enough for accessible individual node and edge interaction. Measure browser frame time, layout/DOM time, element count and memory at fixed graph sizes before choosing a renderer. The current implementation reconstructs the SVG scene on each graph redraw (`app.js:400–412, 503–545`) and has no graph size cap in the inspected UI code. For dense graphs, reduce visible labels and edge decorations, filter by relationship, and render large node/edge collections with Canvas or WebGL while retaining accessible HTML controls for the selected node and keyboard navigation. Preserve the existing position map and compute a static layout outside the main UI thread if layout cost becomes visible. Cytoscape.js documentation identifies graph size, style complexity, edge count and canvas pixel ratio as rendering cost factors and recommends targeted optimization. Its WebGL preview reports a specific example of approximately 1,200 nodes and 16,000 edges moving from about 20 FPS on Canvas to over 100 FPS on WebGL; that result is a project-specific report, not a guarantee for this UI. D3 force documentation recommends computing static layouts for large graphs in a web worker.

### Reference-only media records and previews

Proposition: add an explicit media-reference record keyed by a stable source identity and revision, with fields for canonical URI, provider record ID, title, edition/revision ID, media kind, MIME type, language, duration, creator/uploader, license URI and attribution, source page URI, retrieval/observation time, and optional representation digest/size. Keep a media locator separate from the record URI: page number plus image region for stills/drawings; time start/end for audio/video; transcript language and text locator for transcripts. Record that metadata was observed from a source and avoid presenting a generated thumbnail or transcript as the source original.

For PDFs and drawings, reuse the existing page locator and PDF dimensions. A preview should identify its page, view dimensions and any crop rectangle against the page coordinate frame; preserve the full document link and use a derived preview only when an image-generation/rendering path is separately authorized. IIIF Presentation API provides canvases, content resources, labels and thumbnails; IIIF Image API defines region and output-size requests for image services. These standards are applicable where a source already exposes a IIIF manifest/service; they do not supply PDF rendering by themselves. A local PDF preview could use the current `#page=N` destination or an existing page-rendering service, with page and bounding-box provenance retained.

For time media, represent transcript segments as source-linked annotations with start and end times. W3C Media Fragments supports temporal URI fragments such as `#t=START,END`; W3C Web Annotation distinguishes image, video, sound and text resources and supports targets that identify resource segments. Record the original time base and units explicitly. A transcript segment is a separate representation linked to its media interval, not a replacement for the audio/video source. Schema.org `MediaObject` supplies common fields such as `contentUrl`, `encodingFormat` and ISO 8601 `duration`; it can inform field naming but does not define provenance or revision control.

The current `source_representation` and `acquisition_receipt` fields already cover URL, content type, retrieval time, byte count and SHA-256. A metadata-only reference can leave representation bytes and digests absent; record URI and source record revision separately. If a thumbnail or transcript derivative is later created, give it its own URI/path, digest, tool/version and derivation link. The user requested reference-only media metadata for this assignment; no media was fetched or generated.

### Record-named sources and license evidence

Proposition: represent a source as `(provider, record ID, revision or release ID)` plus a canonical record URL. Keep the provider's page or file title, revision ID, edition/release, observed time, locator and license/attribution fields beside that identity. Store an ordinary URL as a locator to a record, not as the record identity by itself. For mutable web records, retain a version-specific link and separately retain the current canonical page URL.

MediaWiki assigns page IDs and revision IDs. Its REST API returns page identity and latest revision ID; history entries carry revision ID and timestamp. The Action API exposes revision fields. MediaWiki documents `oldid` and `Special:PermaLink/<revision-id>` for viewing a specific version. Record the wiki base URI, page ID, revision ID, timestamp and title; a title-only URL follows the latest page and can change. Wikipedia text and Commons media reuse rights vary by item: Commons says file-page metadata gives author and license, and each file can have different conditions. For Commons image/media records, retain the file page and file revision, creator/credit, license name and URI, source URL, and any changes. The Commons API's `imageinfo` `extmetadata` response currently includes fields such as `Artist`, `Credit` and `LicenseUrl`; its own documentation describes this as a limited transitional format.

Wikidata provides stable entity IDs such as `Q...` and entity URIs of the form `https://www.wikidata.org/entity/Q...`; the data model identifies entities and statements through item/property/value IDs. Keep entity ID, revision ID and revision timestamp where a historical claim matters. DBpedia describes its content as structured extraction from Wikimedia projects and publishes release datasets; record the exact DBpedia release identifier and dataset group, not just the live SPARQL endpoint. Current DBpedia release timing and completeness can change, so capture the release metadata used for a local edition.

Connected Papers says its database connects to Semantic Scholar Paper Corpus under ODC-BY. That is a source-specific data license statement, not permission to copy Connected Papers visual assets or other content. Before reusing any provider data or media, record the license and attribution terms attached to the actual record or dataset revision. No third-party code or media is reused by this note.

## Verification checks for a future authorized implementation

1. Graph defaults: load a fixed fixture and verify depth 2, selected origin, node count, directed edge orientation and unchanged existing depth controls.
2. In-place expansion: click a non-origin node and verify the graph root and prior node coordinates stay fixed while only the selected branch adds nodes; verify `Open as origin` changes the origin explicitly.
3. Navigation: traverse two nodes, expand a branch, change camera, then use Back and verify origin, focus, depth, expanded set, camera, scroll positions and source/query identity restore. Reload history only if persistent history has explicit storage semantics.
4. Random start: use a fixture with known record IDs and a deterministic seed or injected chooser; verify only eligible records can become origins, the selected ID is displayed, and a no-record collection reports an empty result without fabricating a record.
5. Rendering: benchmark fixed fixtures at increasing nodes and edges with representative labels and edge types; report element count, layout and redraw time, interaction frame time, peak memory, browser/device and median/p95. Compare SVG, Canvas and WebGL with equal visual and interaction requirements.
6. Media metadata: validate required source identity, edition/revision, URI, media kind, content type, license and provenance fields; accept absent bytes/digest for a reference-only record. Reject invalid MIME types, negative durations, reversed time ranges, invalid page numbers, and bounding boxes outside the stated page frame.
7. Previews and transcript: verify each PDF/drawing page preview opens the named page and retains the source link; verify image regions use the declared coordinate origin and units; verify audio/video transcript intervals map to the original time base and preserve transcript language and attribution.
8. Provider identity: fixtures should include two revisions of one MediaWiki page, a Commons file with distinct license metadata, one Wikidata entity at two revisions, and two DBpedia releases. Verify canonical identity remains stable while revision/release identity changes; verify UI citations expose attribution and license per record.

## Source register

| Source | URL | Observed 2026-12-16 | Claim used and evidence status |
|---|---|---|---|
| Connected Papers, “About us” | https://www.connectedpapers.com/about | Official product documentation | Similarity graph based on co-citation and bibliographic coupling; force-directed layout; shortest path to origin; paper corpus statement; source claims inspected. |
| Connected Papers, “Academic Accounts” | https://www.connectedpapers.com/academic-accounts | Official product documentation | Seed-paper entry, visual graph, Prior Works and Derivative Works. No random-start or click-expansion claim found on this page. |
| Connected Papers, “Announcing Connected Papers” | https://medium.com/connectedpapers/announcing-connected-papers-a-visual-tool-for-researchers-to-find-and-explore-academic-papers-89146a54c7d4 | Official launch post, 2020 | Node preview and `Build a graph` changes the origin and builds another graph in the background; historical interface description. |
| Cytoscape.js, “Performance” | https://js.cytoscape.org/#performance | Official project documentation | Graph size, styles, edges and canvas pixel ratio affect render cost; optimization guidance. |
| Cytoscape.js, “WebGL Renderer Preview” | https://blog.js.cytoscape.org/2025/01/13/webgl-preview/ | Official project blog | Reports approximately 1,200 nodes/16,000 edges and 20 FPS Canvas versus over 100 FPS WebGL for one EnrichmentMap example; measured claim from that example only. |
| D3, “Simulation” | https://github.com/d3/d3/blob/main/docs/d3-force/simulation.md | Official project documentation | Static layout for large graphs can run in a web worker; source claim inspected. |
| W3C, “Web Annotation Data Model” | https://www.w3.org/TR/annotation-model/ | W3C Recommendation | Defines image, video, sound and text resource types and resource segment targets; normative specification inspected. |
| W3C, “Media Fragments URI 1.0” | https://www.w3.org/TR/media-frags/ | W3C Recommendation | Defines URI fragment syntax for time-based media and temporal intervals; normative specification inspected. |
| IIIF, “Presentation API 3.0” | https://iiif.io/api/presentation/3.0/ | IIIF specification | Defines canvases, content resources, thumbnail fields and duration for timed resources; normative specification inspected. |
| IIIF, “Image API 3.0” | https://iiif.io/api/image/3.0/ | IIIF specification | Defines image region, size, rotation and format request components for image-service previews; normative specification inspected. |
| Schema.org, “MediaObject” | https://schema.org/MediaObject | Vocabulary documentation | Defines content URL, encoding format and ISO 8601 duration fields; vocabulary inspected. |
| MediaWiki, “API:Revisions” | https://www.mediawiki.org/wiki/API:Revisions/en | Official API documentation | Revision ID retrieval through the Action API; source documentation inspected. |
| MediaWiki, “API:REST API/Reference” | https://www.mediawiki.org/wiki/API:REST_API/Reference/en | Official API documentation | Page IDs, latest revision IDs, revision timestamps and history segments; source documentation inspected. |
| MediaWiki, “Help:URL” | https://www.mediawiki.org/wiki/Help:URL | Official help | `oldid` links identify page versions; source documentation inspected. |
| Wikimedia Commons, “Machine-readable data” | https://commons.wikimedia.org/wiki/Help:Machine-readable_data | Official Commons documentation | `imageinfo` with `extmetadata` exposes fields including Artist, Credit and LicenseUrl; documentation describes current metadata as limited/transitional. |
| Wikimedia Commons, “Reusing content outside Wikimedia” | https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia/en | Official Commons guidance | Per-file license and attribution requirements vary; check file description and preserve author/license/source information. |
| Wikidata, “Identifiers” | https://www.wikidata.org/wiki/Wikidata:Identifiers | Official Wikidata documentation | Entity IDs and canonical entity URI pattern. |
| Wikidata, “Data model” | https://www.wikidata.org/wiki/Help:Data_model | Official Wikidata documentation | Item/property/value statement model; source claims inspected. |
| DBpedia, “Latest Core Releases” | https://www.dbpedia.org/resources/latest-core/ | Official DBpedia documentation | DBpedia publishes release groups extracted from Wikipedia and Wikidata; release groups and cadence are provider-owned. |
| DBpedia, “About DBpedia” | https://www.dbpedia.org/about/ | Official DBpedia documentation | DBpedia describes a community effort to extract structured content from Wikimedia projects and expose Linked Data. |

## Local evidence register

| Local source | Evidence used |
|---|---|
| `kb/ui/app.js:250–303, 387–590, 596–626` | API reply assembly, graph state, rendering, depth, branch expansion, node selection, origin switch, exact reads and history trail. |
| `kb/local_ui.py:128–164` | Browser/API validation, dispatch, reply construction and journal events. |
| `tests/test_local_ui.py:118–131, 160–169` | Existing graph depth, selection, layout-position and Back behavior. |
| `kb/schema.sql:1–14` | Source document, edition, section, statements and acquisition receipt. |
| `kb/source_representation.sql:1–10` | Edition representation URL, SHA-256, bytes, MIME type and retrieval time. |
| `kb/ontology.sql:32–55` | Passage-backed or reference-only meaning with title, URI, edition and locator. |
| `kb/EXTRACT.md:3, 66–88` | Supported extraction formats, PDF metadata and picture provenance limits. |
| `kb/external_sources.py:8–11, 42–64, 70–105` | Supported Wikipedia/DBpedia identities, local edition attribution and revision parsing. |
| `tests/test_external_sources.py:14–78` | Existing provider fixtures and source outcomes. |
