"""Convert each unstructured source into one DoclingDocument JSON file with local models. The script writes no database.

Input: source lists (JSON Lines with id, path, sha256, language). Formats: PDF with text, scan, image, DOCX, PPTX, HTML,
Markdown and text. Output for each source:

  OUT/docling/ID.json       the DoclingDocument. A PDF or image item holds its page and its box in `prov`.
  OUT/ocr/ID.lines.jsonl    each OCR line: page, block, paragraph, line, bbox (points from the top left; pixels for an image), text, confidence, words.
  OUT/docling/ID.run.json   source digest, output digest, versions, model snapshots, options, device, state of each page.
  OUT/logs/docling-convert.jsonl   one line for each load of the models, each conversion and each error.

A source without a language tag has the tag `und`. Its run file has the note `source language unknown` when a page took the
OCR route, and the reply counts these sources in `language_unknown`.

The script writes the run file last. A run file whose digests agree with the files marks a finished result.

Routes of a page: `text` reads the PDF text layer. `ocr` reads a page with a picture and fewer than 30 characters.
`ocr_broken_text_layer` reads a page whose text layer does not agree with its drawn text. Tesseract gives the words, and
the class LineModel joins the words of one line into one cell. Each item of an OCR page holds the meta keys
ocr__engine, ocr__version, ocr__languages and ocr__confidence (0 to 100).

Each worker process loads the models one time. The process reads the models from the local cache and downloads nothing.
A source with an equal key (source digest, versions, model snapshots, options, device, OCR languages) needs no new run.
"""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime, timezone
import functools
import hashlib
from importlib.metadata import version
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

os.environ['HF_HUB_OFFLINE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ocr_pages  # noqa: E402

METHOD_VERSION = '1'
UNDETERMINED = 'und'  # BCP 47 tag of a text without a known language
LANGUAGE_UNKNOWN = 'source language unknown'
RANGE_PAGES = 50
DPI = 300
IMAGE_PIXELS = 3508  # long side of an image for Tesseract: an A4 page at 300 dots per inch
GAP_HEIGHTS = 2     # a gap of more line heights divides one line into two cells
SHORT_TEXT = 30
LAYOUT_REVISION = '8f39ad3c0b4c58e9c2d2c84a38465abf757272d8'
PDF_SUFFIXES = ('.pdf',)
IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.webp')
OFFICE_SUFFIXES = ('.docx', '.pptx')
MARKUP_SUFFIXES = ('.html', '.htm', '.md')
TEXT_SUFFIXES = ('.txt', '.rst', '.rmd', '.asc', '.org')  # kb/extract.py TEXT_SUFFIXES
SUFFIXES = PDF_SUFFIXES + IMAGE_SUFFIXES + OFFICE_SUFFIXES + MARKUP_SUFFIXES + TEXT_SUFFIXES
PACKAGES = ('docling', 'docling-core', 'docling-parse', 'docling-ibm-models', 'torch', 'transformers', 'pypdfium2')


class ConversionError(RuntimeError):
    """The source has no usable document. The message holds the cause."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def file_sha256(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    temporary.write_text(text, encoding='utf-8')
    os.replace(temporary, path)


@functools.lru_cache(maxsize=1)
def tesseract():
    """Version, language codes and data folder of the local Tesseract program, or None when it is absent."""
    if not shutil.which('tesseract'):
        return None
    try:
        line = subprocess.run(['tesseract', '--version'], capture_output=True, text=True, check=True)
        listing = subprocess.run(['tesseract', '--list-langs'], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    head, *names = listing.split('\n')
    folder = head.split('"')[1] if head.count('"') >= 2 else ''
    return dict(version=(line.stdout or line.stderr).split('\n')[0].split(' ')[-1], languages=sorted(set(names) - {''}),
                folder=folder)


@functools.lru_cache(maxsize=None)
def traineddata_sha256(folder, code):
    path = Path(folder) / f'{code}.traineddata'
    return file_sha256(path) if path.is_file() else None


def is_unknown(tag):
    """True when the source states no language: no tag, or the tag `und`."""
    return not tag or tag.split('-')[0].lower() == UNDETERMINED


def ocr_languages(tag):
    """(codes, absent) for a language tag. `absent` names the language data that the computer lacks. A source without a
    tag has the tag `und`: no language is known, and `absent` is None."""
    found, tag = tesseract(), tag or UNDETERMINED
    if found is None:
        return [], None
    wanted = ocr_pages.TESSERACT_LANGUAGES.get(tag.split('-')[0].lower())
    absent = None if is_unknown(tag) or wanted in found['languages'] else wanted or tag
    code = ocr_pages.tesseract_language(tag, set(found['languages']))
    return [code] if code in found['languages'] else [], absent


def device_name(device='auto'):
    if device != 'auto':
        return device
    import torch
    return 'mps' if torch.backends.mps.is_available() else 'cuda' if torch.cuda.is_available() else 'cpu'


def snapshots():
    """The commit of each model of the local cache. ConversionError when a model is absent."""
    from huggingface_hub.constants import HF_HUB_CACHE
    from docling.datamodel.pipeline_options import LayoutOptions
    name = LayoutOptions().model_spec.repo_id.replace('/', '--')
    layout = Path(HF_HUB_CACHE) / f'models--{name}' / 'snapshots' / LAYOUT_REVISION
    table = Path(HF_HUB_CACHE) / 'models--docling-project--docling-models' / 'refs' / 'v2.3.0'
    for path in (layout, table):
        if not path.exists():
            raise ConversionError(f'model absent in the local cache: {path.parent.parent.name}')
    return dict(layout=LAYOUT_REVISION, table=table.read_text().strip())


def line_model():
    """The OCR class of the pipeline and its options class, registered in the OCR factory of docling."""
    if hasattr(line_model, 'classes'):
        return line_model.classes
    import pandas
    from typing import ClassVar, Literal
    from docling.datamodel.pipeline_options import TesseractCliOcrOptions
    from docling.models.factories import get_ocr_factory
    from docling.models.stages.ocr.tesseract_ocr_cli_model import TesseractOcrCliModel
    from docling_core.types.doc import BoundingBox, CoordOrigin

    class LineOptions(TesseractCliOcrOptions):
        kind: ClassVar[Literal['tesseract_lines']] = 'tesseract_lines'

    class LineModel(TesseractOcrCliModel):
        """Reads the pages of `job` with Tesseract and gives one cell for each part of a line."""
        job = dict(scan_pages=frozenset(), codes=(), lines={}, errors={}, broken=set(), image=False)

        @classmethod
        def get_options_type(cls):
            return LineOptions

        def get_ocr_rects(self, page):
            broken = page._broken_text_layer
            if broken:
                self.job['broken'].add(page.page_no)
            if not broken and page.page_no not in self.job['scan_pages'] or not self.job['codes']:
                return []
            return [BoundingBox(l=0, t=0, r=page.size.width, b=page.size.height, coord_origin=CoordOrigin.TOPLEFT)]

        def __call__(self, conv_res, page_batch):
            for page in page_batch:
                self.page_no, self.keys = page.page_no, []
                self.scale = DPI / 72
                if self.job['image'] and page.size:  # the unit of an image page is the pixel
                    self.scale = min(DPI / 72, max(1, IMAGE_PIXELS / max(page.size.width, page.size.height)))
                yield from super().__call__(conv_res, [page])

        def _run_tesseract(self, ifilename, osd):
            self._native_codes = list(self.job['codes'])
            try:
                words = super()._run_tesseract(ifilename, osd)
            except Exception as error:
                self.job['errors'][self.page_no] = f'{type(error).__name__}: {error}'
                raise
            rows, self.keys = line_cells(words.itertuples())
            return pandas.DataFrame(rows, columns=['text', 'conf', 'left', 'top', 'width', 'height'])

        def post_process_cells(self, ocr_cells, page, conv_res, priority=None):
            for cell, key in zip(ocr_cells, self.keys):
                box = cell.rect.to_bounding_box().to_top_left_origin(page.size.height)
                self.job['lines'].setdefault(page.page_no, []).append(
                    dict(page=page.page_no, **key, bbox=[round(float(v), 1) for v in (box.l, box.t, box.r, box.b)],
                         text=cell.text, confidence=round(cell.confidence * 100, 1)))
            super().post_process_cells(ocr_cells, page, conv_res, priority)

    get_ocr_factory(allow_external_plugins=False).register(LineModel, 'kb', __name__)
    line_model.classes = LineOptions, LineModel
    return line_model.classes


def line_cells(words):
    """Join Tesseract words (block_num, par_num, line_num, word_num, left, top, width, height, conf, text) into lines.

    Return the cells and the key of each cell. A gap of more than GAP_HEIGHTS word heights starts a new cell, because the
    cells of one table row lie on one line.
    """
    groups = {}
    for word in words:
        groups.setdefault((int(word.block_num), int(word.par_num), int(word.line_num)), []).append(word)
    rows, keys = [], []
    for key in sorted(groups):
        parts = []
        for word in sorted(groups[key], key=lambda w: int(w.word_num)):
            if parts and word.left - parts[-1][-1].left - parts[-1][-1].width <= GAP_HEIGHTS * word.height:
                parts[-1].append(word)
            else:
                parts.append([word])
        for part in parts:
            left, top = min(w.left for w in part), min(w.top for w in part)
            rows.append(dict(text=ocr_pages.join_words([str(w.text).strip() for w in part]),
                             conf=sum(float(w.conf) for w in part) / len(part), left=left, top=top,
                             width=max(w.left + w.width for w in part) - left,
                             height=max(w.top + w.height for w in part) - top))
            keys.append(dict(block=key[0], paragraph=key[1], line=key[2], words=len(part)))
    return rows, keys


_converters = {}


def options_record(device):
    return dict(method_version=METHOD_VERSION, range_pages=RANGE_PAGES, dpi=DPI, gap_heights=GAP_HEIGHTS,
                table_mode='accurate', num_threads=4, replace_broken_text_layer=True, document_timeout=None, device=device)


def converter(device):
    """The one DocumentConverter of this process for a device, with its models in memory."""
    if device in _converters:
        return _converters[device]
    from docling.datamodel.accelerator_options import AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (LayoutOptions, PdfPipelineOptions, TableFormerMode,
                                                    TableStructureOptions)
    from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption
    snapshots()
    options = PdfPipelineOptions(
        do_ocr=tesseract() is not None, do_table_structure=True, document_timeout=None,
        table_structure_options=TableStructureOptions(mode=TableFormerMode.ACCURATE),
        layout_options=LayoutOptions(model_spec=LayoutOptions().model_spec.model_copy(update={'revision': LAYOUT_REVISION})),
        accelerator_options=AcceleratorOptions(device=device, num_threads=4))
    if options.do_ocr:
        start = [c for c in ('eng', *tesseract()['languages']) if c in tesseract()['languages'] and c != 'osd'][:1]
        options.ocr_options = line_model()[0](lang=start, scale=DPI / 72, replace_broken_text_layer=True)
    built = DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.IMAGE],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options),
                        InputFormat.IMAGE: ImageFormatOption(pipeline_options=options)})
    built.initialize_pipeline(InputFormat.PDF)
    os.environ['OMP_THREAD_LIMIT'] = '1'  # one thread for each Tesseract process; the models started their threads above
    _converters[device] = built
    return built


def pdf_sizes_and_scans(path):
    """Page sizes in points, and the pages with a picture and fewer than SHORT_TEXT characters."""
    import pypdfium2
    import pdf_pages
    sizes, scans = {}, set()
    with pypdfium2.PdfDocument(path) as document:
        for number in range(1, len(document) + 1):
            page = document[number - 1]
            try:
                sizes[number] = tuple(page.get_size())
                try:
                    short = len(page.get_textpage().get_text_range().strip()) < SHORT_TEXT
                except pypdfium2.PdfiumError:
                    short = True
            finally:
                page.close()
            if short:
                try:
                    if pdf_pages.shows_picture(document, number):
                        scans.add(number)
                except Exception:  # an unreadable drawing gets the OCR route
                    scans.add(number)
    return sizes, scans


def second_text(path, page):
    """The text of one PDF page from pdftotext, or an empty text."""
    try:
        return subprocess.run(['pdftotext', '-layout', '-f', str(page), '-l', str(page), str(path), '-'],
                              capture_output=True, timeout=120, check=True).stdout.decode('utf-8', 'replace').strip('\f\n')
    except (OSError, subprocess.SubprocessError):
        return ''


def image_type(name, media_type):
    """(media type for the document, note or None) of an image format. The document library accepts a closed list of media
    types. A format outside it gets `application/octet-stream`, the type of a file without a known type, and a note."""
    from docling_core.types.doc.document import DocumentOrigin
    from pydantic import ValidationError
    try:
        if media_type:
            DocumentOrigin(mimetype=media_type, binary_hash=0, filename=name or 'image')
            return media_type, None
    except ValidationError:
        pass
    return 'application/octet-stream', (f'image format {name or "unknown"}: media type {media_type or "unknown"}; '
                                        'the document holds application/octet-stream')


def join_ranges(documents, name, origin, sizes):
    """One document from the documents of the page ranges, with an entry for each page of the source."""
    from docling_core.types.doc import DoclingDocument, Size
    document = documents[0] if len(documents) == 1 else (
        DoclingDocument.concatenate(documents) if documents else DoclingDocument(name=name))
    document.name, document.origin = name, origin
    for number, (width, height) in sizes.items():
        if number not in document.pages:
            document.add_page(number, Size(width=width, height=height))
    document.pages = dict(sorted(document.pages.items()))
    return document


def mark_ocr_items(document, lines, codes):
    """Write engine, version, languages and confidence into each item that holds OCR lines."""
    from docling_core.types.doc.document import BaseMeta, FloatingItem, FloatingMeta, PictureItem, PictureMeta
    if not lines:
        return
    for item in [*document.texts, *document.tables, *document.pictures]:
        inside = []
        for prov in item.prov:
            page = document.pages.get(prov.page_no)
            if prov.page_no not in lines or page is None:
                continue
            box = prov.bbox.to_top_left_origin(page.size.height)
            inside += [row for row in lines[prov.page_no]
                       if box.l <= (row['bbox'][0] + row['bbox'][2]) / 2 <= box.r
                       and box.t <= (row['bbox'][1] + row['bbox'][3]) / 2 <= box.b]
        if not inside:
            continue
        kind = PictureMeta if isinstance(item, PictureItem) else FloatingMeta if isinstance(item, FloatingItem) else BaseMeta
        words = sum(row['words'] for row in inside)
        item.meta = kind.model_validate({
            **(item.meta.model_dump(mode='json', exclude_none=True) if item.meta else {}),
            'ocr__engine': 'tesseract', 'ocr__version': tesseract()['version'], 'ocr__languages': '+'.join(codes),
            'ocr__confidence': round(sum(row['confidence'] * row['words'] for row in inside) / words, 1)})


def score(value):
    return None if value is None or value != value else round(float(value), 4)


def convert_pages(path, sizes, scans, codes, device, image=False):
    """Convert the pages in ranges. Return (documents, page records, OCR lines). One failed page stops no other page."""
    from docling.datamodel.base_models import ConversionStatus
    built = converter(device)
    job = line_model()[1].job if tesseract() else dict(lines={}, errors={}, broken=set())
    job.update(scan_pages=frozenset(scans), codes=tuple(codes), lines={}, errors={}, broken=set(), image=image)
    documents, records = [], {}

    def run(first, last):
        try:
            result = built.convert(path, page_range=(first, last), raises_on_error=False)
        except Exception as error:
            return None, f'{type(error).__name__}: {error}'
        errors = '; '.join(error.error_message for error in result.errors)
        good = result.status == ConversionStatus.SUCCESS
        return result, None if good else errors or f'status {result.status.value}'

    def keep(result, pages):
        documents.append(result.document)
        for page in pages:
            confidence = result.confidence.pages.get(page)
            records[page] = dict(page=page, route='text', error=None, **{
                name: score(getattr(confidence, name, None)) for name in ('parse_score', 'layout_score', 'ocr_score')})

    total = max(sizes, default=0)
    for first in range(1, total + 1, RANGE_PAGES):
        last = min(first + RANGE_PAGES - 1, total)
        result, error = run(first, last)
        if error is None:
            keep(result, range(first, last + 1))
            continue
        for page in range(first, last + 1):
            job['lines'].pop(page, None)
            result, error = run(page, page)
            if error is None:
                keep(result, [page])
            else:
                records[page] = dict(page=page, route='failed', error=error, parse_score=None, layout_score=None,
                                     ocr_score=None)
    for page, record in records.items():
        if record['route'] == 'failed':
            continue
        if page in scans or page in job['broken']:
            record['route'] = 'ocr' if page in scans else 'ocr_broken_text_layer'
            if not codes:
                record['error'] = 'no Tesseract program or no language data'
            elif page in job['errors']:
                record['error'] = job['errors'][page]
            rows = job['lines'].get(page, [])
            words = sum(row['words'] for row in rows)
            record['ocr_confidence'] = round(sum(r['confidence'] * r['words'] for r in rows) / words, 1) if words else 0.0
            text = '\n'.join(row['text'] for row in rows)
            record['ocr_state'] = 'failed' if record['error'] else ocr_pages.ocr_state(text, record['ocr_confidence'])
    return documents, [records[page] for page in sorted(records)], job['lines']


def cache_key(digest, languages, device, suffix):
    """(key, content) that names a conversion."""
    found = tesseract()
    models = suffix in PDF_SUFFIXES + IMAGE_SUFFIXES
    content = dict(source_sha256=digest, versions={name: version(name) for name in PACKAGES})
    if models:
        content.update(model_snapshots=snapshots(), options=options_record(device), ocr_languages=languages,
                       tesseract=found['version'] if found else None,
                       traineddata_sha256={code: traineddata_sha256(found['folder'], code) for code in languages})
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest(), content


def finished(out, source_id, key=None, digest=None):
    """The run record of a finished conversion whose files hold the recorded digests, else None."""
    out = Path(out)
    try:
        record = json.loads((out / 'docling' / f'{source_id}.run.json').read_text(encoding='utf-8'))
        if (key and record['key'] != key or digest and record['source_sha256'] != digest
                or file_sha256(out / 'docling' / f'{source_id}.json') != record['docling_sha256']
                or record['lines_sha256'] and file_sha256(out / 'ocr' / f'{source_id}.lines.jsonl') != record['lines_sha256']):
            return None
        return record
    except (OSError, ValueError, KeyError, TypeError):
        return None


def convert_file(path, source_id, out, language=None, registered=None, device='auto', scan_pages=(), force=False):
    """Convert one source and write its files. Return the run record; `skipped` states that the files were present."""
    from docling_core.types.doc.document import DocumentOrigin
    path, suffix, started = str(Path(path).resolve()), Path(path).suffix.lower(), time.monotonic()
    if suffix not in SUFFIXES:
        raise ConversionError(f'no reader for the suffix {suffix or "none"}')
    if suffix in TEXT_SUFFIXES:
        import extract
        if extract.is_pgp_file(path):
            raise ConversionError(extract.PGP_REASON)
    if Path(source_id).name != source_id or source_id in ('', '.', '..'):
        raise ConversionError('the source ID is no file name')
    digest = file_sha256(path)
    if registered and registered != digest:
        raise ConversionError('the file digest differs from the source list')
    models = suffix in PDF_SUFFIXES + IMAGE_SUFFIXES
    codes, absent = ocr_languages(language) if models else ([], None)
    device = device_name(device) if models else 'none'
    key, content = cache_key(digest, codes, device, suffix)
    kept = None if force else finished(out, source_id, key)
    if kept:
        routes = {page['page']: page['route'] for page in kept['pages']}
        if not any(routes.get(page) == 'text' for page in scan_pages):
            return dict(kept, skipped=True)
    load_seconds = None
    pages, lines, notes = [], {}, []
    if models:
        if device not in _converters:
            begin = time.monotonic()
            converter(device)
            load_seconds = round(time.monotonic() - begin, 2)
        if suffix in PDF_SUFFIXES:
            sizes, scans = pdf_sizes_and_scans(path)
            scans |= set(scan_pages) & set(sizes)
            mimetype = 'application/pdf'
        else:
            from PIL import Image
            with Image.open(path) as image:
                sizes = {n: image.size for n in range(1, getattr(image, 'n_frames', 1) + 1)}
                mimetype, note = image_type(image.format, Image.MIME.get(image.format))
                notes += [note] if note else []
            scans = set(sizes)
        if not sizes:
            raise ConversionError('the source holds no page')
        if absent and scans:
            notes.append(f'OCR language data absent: {absent}; used: {"+".join(codes) or "none"}')
        if scans and is_unknown(language):
            notes.append(f'{LANGUAGE_UNKNOWN}; OCR language used: {"+".join(codes) or "none"}')
        documents, pages, lines = convert_pages(path, sizes, scans, codes, device,
                                                suffix in IMAGE_SUFFIXES)
        document = join_ranges(documents, source_id, DocumentOrigin(
            mimetype=mimetype, binary_hash=int(digest[:16], 16), filename=Path(path).name), sizes)
        mark_ocr_items(document, lines, codes)
        if suffix in PDF_SUFFIXES:
            for page in pages:
                if page['error'] or page['route'] == 'ocr_broken_text_layer':
                    page['second_text'] = second_text(path, page['page'])
    else:
        import extract
        document = (extract.text_document(path, source_id, digest) if suffix in TEXT_SUFFIXES
                    else extract.convert_other(path))
    if file_sha256(path) != digest:
        raise ConversionError('the source changed during the conversion')
    failed = [page['page'] for page in pages if page['error']]
    out = Path(out)
    text = json.dumps(document.export_to_dict(), ensure_ascii=False, indent=1) + '\n'
    rows = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for page in sorted(lines) for row in lines[page])
    if rows:
        write_atomic(out / 'ocr' / f'{source_id}.lines.jsonl', rows)
    write_atomic(out / 'docling' / f'{source_id}.json', text)
    tools = dict(content['versions'])
    if any(page['route'].startswith('ocr') for page in pages) and content['tesseract']:
        tools['tesseract'] = content['tesseract']
    record = dict(source_id=source_id, key=key, tools=tools, docling_sha256=hashlib.sha256(text.encode()).hexdigest(),
                  lines_sha256=hashlib.sha256(rows.encode()).hexdigest() if rows else None, **content, device=device,
                  ocr_language_absent=absent,
                  status='partial' if failed else 'complete', failed_pages=failed, notes=notes, pages=pages,
                  time=now(), seconds=round(time.monotonic() - started, 2), load_seconds=load_seconds)
    write_atomic(out / 'docling' / f'{source_id}.run.json', json.dumps(record, ensure_ascii=False, indent=1) + '\n')
    return dict(record, skipped=False)


def _work(job):
    """Run one job in a worker. Return (source ID, short record, error)."""
    try:
        record = convert_file(**job)
        return job['source_id'], dict(event='skipped' if record['skipped'] else 'converted', status=record['status'],
                                      pages=len(record['pages']), failed_pages=record['failed_pages'], notes=record['notes'],
                                      seconds=record['seconds'], load_seconds=record['load_seconds'],
                                      docling_sha256=record['docling_sha256'], process=os.getpid()), None
    except Exception as error:  # one source stops no other source
        return job['source_id'], None, f'{type(error).__name__}: {error}'[:2000]


def run_jobs(jobs, workers, log, work=_work):
    """Run the jobs in worker processes. A job whose process stops runs one more time. Return the counts."""
    counts, waiting = dict(converted=0, skipped=0, partial=0, failed=0, pages=0, language_unknown=0), list(jobs)
    again = []

    def finish(source_id, record, error):
        if error:
            counts['failed'] += 1
            log(dict(event='error', source_id=source_id, error=error))
            return
        if record['load_seconds'] is not None:
            log(dict(event='load', process=record['process'], seconds=record['load_seconds']))
        counts[record['event']] += 1
        counts['partial'] += record['status'] == 'partial'
        counts['pages'] += record['pages']
        counts['language_unknown'] += any(note.startswith(LANGUAGE_UNKNOWN) for note in record.get('notes') or ())
        log(dict(source_id=source_id, **record))

    def pool(width):
        return ProcessPoolExecutor(width, mp_context=multiprocessing.get_context('spawn'))
    while waiting:
        running = {}
        with pool(workers) as processes:
            try:
                while waiting or running:
                    while waiting and len(running) < workers:
                        job = waiting[0]
                        running[processes.submit(work, job)] = job
                        waiting.pop(0)
                    for future in wait(running, return_when=FIRST_COMPLETED).done:
                        result = future.result()
                        running.pop(future)
                        finish(*result)
            except BrokenProcessPool:
                again += running.values()
    # A second attempt runs alone in its process: a source that stops its process stops no other source.
    for job in again:
        with pool(1) as processes:
            try:
                finish(*processes.submit(work, job).result())
            except BrokenProcessPool:
                finish(job['source_id'], None, 'the worker process stopped two times')
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source-list', type=Path, action='append', required=True, help='JSON Lines source list')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--ids', nargs='+', help='convert these source IDs only')
    parser.add_argument('--languages', type=Path, help='output of kb/detect_languages.py, for a source without a language')
    parser.add_argument('--scan-pages', type=Path, help='scan page list of kb/pdf_pages.py: more pages for the OCR route')
    parser.add_argument('--workers', type=int, choices=(1, 2, 3), default=1)
    parser.add_argument('--device', choices=('auto', 'cpu', 'mps', 'cuda'), default='auto')
    parser.add_argument('--force', action='store_true', help='convert again when the key is equal')
    args = parser.parse_args(argv)
    detected = {row['source_id']: row.get('language') for row in
                (json.loads(args.languages.read_text(encoding='utf-8')) if args.languages else [])}
    scans = json.loads(args.scan_pages.read_text(encoding='utf-8')) if args.scan_pages else {}
    jobs, other = {}, 0
    for source_list in args.source_list:
        for line in source_list.read_text(encoding='utf-8').split('\n'):
            if not line.strip():
                continue
            entry = json.loads(line)
            if args.ids and entry['id'] not in args.ids or entry['id'] in jobs:
                continue
            if Path(entry['path']).suffix.lower() not in SUFFIXES:
                other += 1
                continue
            language = entry.get('language') or detected.get(entry['id'])
            jobs[entry['id']] = dict(
                path=os.path.normpath(source_list.parent / entry['path']), source_id=entry['id'], out=str(args.out),
                language=language[0] if isinstance(language, list) and language else language or None,
                registered=entry.get('sha256'), device=args.device, scan_pages=scans.get(entry['id'], ()), force=args.force)
    path = args.out / 'logs' / 'docling-convert.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with path.open('a', encoding='utf-8') as stream:
        def log(record):
            stream.write(json.dumps(dict(time=now(), **record), ensure_ascii=False) + '\n')
            stream.flush()
        for name in sorted(set(args.ids or ()) - set(jobs)):
            log(dict(event='error', source_id=name, error='no unstructured source with this ID in the source lists'))
        counts = run_jobs(list(jobs.values()), args.workers, log)
    counts.update(other_formats=other, unknown_ids=len(set(args.ids or ()) - set(jobs)),
                  seconds=round(time.monotonic() - started, 1))
    print(json.dumps(counts))
    return 1 if counts['failed'] or counts['unknown_ids'] else 0


if __name__ == '__main__':
    sys.exit(main())
