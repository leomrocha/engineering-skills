# Reference-only multimedia interface

[Engineering Skills](../README.md) › [Memory and knowledge](../DOCUMENTATION.md#memory-and-knowledge)

## Record storage

`kb/media_reference.sql` adds the optional `media_reference` and `media_segment` tables to an existing common knowledge database. `media_reference` stores a stable `(provider, record_id, revision)` identity, pinned record URI, optional media and source-page URIs, media type and MIME type, title, language, duration in milliseconds, creator, per-record license and attribution, observation timestamp, linked source statement and optional passage, local relative path, locator JSON and provider metadata JSON. `media_segment` stores transcript, caption, chapter, description, page and figure text with language, time interval in milliseconds, page number, coordinate-frame region, source locator and attribution. These tables store no image, audio, video or PDF bytes.

At least one of `source_statement_id` and `passage_id` must identify a stored source record. The normal `kb/load_sources.py` builder creates passages with a canonical `passage_id`, `section_id`, edition and document; a media reference can point directly to that passage without adding a source statement or duplicating builder rows. Segment times use integer milliseconds. Page numbers start at 1. Image and page regions use `x`, `y`, `width`, `height`, `frame_width` and `frame_height` in the same page or image coordinate frame.

## Explicit writer command

The writer accepts one JSON object on standard input and writes one metadata record to an existing SQLite knowledge database:

```sh
uv run --no-project --no-cache --offline --python .venv/bin/python -- \
  python -B kb/media_reference.py --db PATH_TO_EXISTING_KB.sqlite3 \
  --media-root PATH_TO_MEDIA_DIRECTORY add < media-record.json
```

Omit `--media-root` when `local_path` is absent. The writer never creates a database, copies media bytes, reads a URL, or performs a remote request. A repeated provider/record/revision tuple succeeds only when its metadata and text segments match the stored rows. A changed record requires a new revision identity. A missing local file may retain its safe relative path; restoring that file makes the existing reference usable again.

The writer accepts HTTPS URIs without credentials and rejects local or reserved hosts. A local path uses POSIX relative syntax under the explicitly supplied media root. The writer rejects absolute paths, `..`, drive syntax and symlink components. The preview route opens the path through directory file descriptors with no-follow flags, checks that the target is a regular file, and supports one HTTP byte range for audio/video seeking.

Named providers use record identity evidence:

| `provider` | Identity checks |
|---|---|
| `wikipedia` | Numeric page ID in `record_id`, matching `metadata.page_id`, numeric revision ID, and a Wikipedia `/w/index.php?...&oldid=REVISION` canonical permalink. |
| `commons` | `File:` record ID, matching Commons file title, numeric file-page revision ID and matching `oldid`; the schema retains creator, license and attribution per file, and the UI labels absent rights metadata. |
| `wikidata` | A `Q` entity ID in `record_id`, matching Wikidata entity URI and numeric revision ID. |
| `dbpedia` | A resource path matching `record_id` and a nonempty dataset release in `revision`. |
| `url`, `other` | A stable supplied record ID/revision pair and at least one source evidence identity: `source_statement_id` or `passage_id`. |

## Read-only catalog interface

Catalog capability discovery advertises `media_record` only when both media tables exist. MCP and browser calls can use:

| Tool | Inputs | Output |
|---|---|---|
| `search_kbs` | Existing search fields, optional `media_types` array and `language` | Ordinary record matches plus media metadata and matching transcript/caption segments. |
| `media_record` | `kb`, `id` | One complete media record and its ordered segments. |
| `open_record` | `kb`, `kind: "media"`, `id` | One media graph node with source-statement and passage edges. |
| `graph_neighbors` | `kb`, `kind`, `id`, optional `rev`, `direction`, `limit` (1–200) and `offset` (0–10,000) | One bounded neighbor page, directed links, and `page.has_more` / `page.next_offset`. Combined pages interleave incoming and outgoing links. An exhausted continuation bound returns `outcome: "incomplete"` with a reason and no next offset. |

Every MCP and HTTP read call leaves the SQLite connection query-only. The explicit `media_reference.py add` command owns writes.

The search page exposes a media-type selector for `image`, `audio`, `video`, `document`, `drawing`, `transcript` and `other`. The selector filters media matches while the normal record search remains available. Search indexes title, provider record ID, creator, license name, attribution, canonical URI and media segment text; the API also filters media records by language.

## Local UI previews

Start the browser UI with an explicit media root when local previews are needed:

```sh
python -B kb/local_ui.py --port 8765 --media-root PATH_TO_MEDIA_DIRECTORY
```

The UI renders only local media bytes through its same-origin `/media?kb=ALIAS&id=ID` route. The route serves inline PNG/image, audio, video and PDF MIME types and supports byte-range playback. The UI never embeds or preloads `media_uri`; it presents pinned record, source page, source media and license URIs as links that a reader activates.

The media inspector shows record identity, revision, observation time, creator, license, attribution, source links, page and figure locators, transcript language, chapters and timecodes. Local images include zoom and saved region overlays. Audio and video players expose native controls and transcript/chapter time links. PDF previews open the referenced page and provide page buttons with figure captions and source locators. A missing local file shows recovery instructions while the record and provenance remain searchable.

The node inspector displays stored incoming and outgoing graph records, source evidence links, statement definitions, aliases and languages, examples, passage navigation, raw record IDs, and a load-more action for a following neighbor page. Random origins can filter by source, node type and subject. Back history retains neighbor-page state. Ordinary records expose explicit provider URI or permalink fields as links for supported Wikimedia, Wikidata and DBpedia hosts. The inspector constructs a Wikipedia page permalink only when a live result includes the known Wikipedia API endpoint and numeric page identity; it builds a DBpedia link only from an explicit DBpedia resource URI. It performs no automatic remote fetch. Hover previews use the same local-only media route.

## Verification commands

Run the writer, path, source identity, search, graph and read-only tests with:

```sh
uv run --no-project --no-cache --offline --python .venv/bin/python -- \
  python -B -m unittest discover -s tests -p test_media_reference.py -v
```

Run the actual UI in the existing Chromium runtime with generated local PNG, WAV, WebM and PDF fixtures using:

```sh
CHROMIUM=/path/to/existing/chrome-headless-shell \
  uv run --no-project --no-cache --offline --python .venv/bin/python -- \
  python -B tests/bench_media_ui_browser.py
```

The browser harness checks local image decoding and figure text, Commons license display, audio/video duration and timecode seeking, PDF page 2 navigation, and zero external network requests.
