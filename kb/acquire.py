"""Download one authorized publisher file when the file is missing, and record it in a JSON Lines source list.

The command downloads DOWNLOAD_URL to --path only when no file exists at --path. An existing file is never replaced
and no network call happens for it. Then the command adds or updates one entry of the source list --source-list
(one JSON object per line, one line per source file). The entry holds: id, path, title, publisher, edition, url,
download_url, licence, sha256, extraction. path is relative to the folder of the source list, or absolute. The
command writes a relative path when the file and the source list lie inside the repository root, else an absolute
path.
extraction is the location of the Docling extraction of the source (a DoclingDocument JSON file), relative to the
folder of the source list, or null; kb/extract.py writes it (record_extractions), and this command keeps the value of
an existing entry. The entry has the key id as identity: an entry with the same id is updated, an entry with another
id stays. No side file per source. Other commands read the list: kb/extract.py, kb/load_sources.py.
Invalid source mark: when the download fails (for example HTTP status 404), when the response or the file at --path
holds no byte, or when the command cannot read the file at --path, the command writes the entry with the keys
"status": "invalid-source" and "reason" (the cause as text, for example "HTTP status 404" or "empty file"). sha256
is then null when no readable file exists. The command prints the result and exits with code 2. A later call that
reads the file removes both keys. An entry without the mark holds neither key. No database row holds the mark.
Usage: uv run python -B kb/acquire.py DOWNLOAD_URL --path FILE --source-list FILE --id ID [--title TEXT]
       [--publisher TEXT] [--edition TEXT] [--url PUBLICATION_URL] [--licence TEXT]
"""
import argparse
import datetime
import hashlib
import http.client
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

LIMIT = 64 * 1024**2
INVALID_SOURCE = 'invalid-source'  # value of the key status of an entry whose file code cannot download or read


class InvalidSource(ValueError):
    """The download of a source failed or gave no byte. The message is the reason of the invalid source mark."""


class SamePublisher(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, url):
        target = urllib.parse.urlsplit(url)
        if target.scheme != 'https' or target.netloc != urllib.parse.urlsplit(req.full_url).netloc:
            raise ValueError('review cross-publisher redirect separately')
        return super().redirect_request(req, fp, code, msg, headers, url)


def acquire(url, save=None):
    """Stream the response into a SHA-256 digest.

    With save, the bytes also go to a temporary file in the directory of save.
    The temporary file becomes save only after the full response passes the checks.
    An existing save path is never replaced. On failure no file remains.
    InvalidSource when the publisher answers with an HTTP error status, when the connection fails, when a redirect
    leaves the publisher, when the response exceeds LIMIT or when the response holds no byte.
    """
    target = urllib.parse.urlsplit(url)
    if target.scheme != 'https' or target.username or target.password:
        raise ValueError('expected authorized HTTPS publication')
    destination = None
    if save is not None:
        destination = Path(save).absolute()
        if destination.exists() or destination.is_symlink():
            raise ValueError(f'save path exists: {destination}')
        if not destination.parent.is_dir():
            raise ValueError(f'save directory missing: {destination.parent}')
    stream = None
    try:
        if destination is not None:
            stream = tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.acquire-', delete=False)
        try:
            with urllib.request.build_opener(SamePublisher).open(url, timeout=30) as response:
                digest = hashlib.sha256()
                size = 0
                while chunk := response.read(65536):
                    size += len(chunk)
                    if size > LIMIT:
                        raise InvalidSource('publication exceeds pilot limit')
                    digest.update(chunk)
                    if stream is not None:
                        stream.write(chunk)
                receipt = dict(url=response.url, sha256=digest.hexdigest(), bytes=size,
                               content_type=response.headers.get_content_type(),
                               retrieved=datetime.datetime.now(datetime.timezone.utc).isoformat())
        except urllib.error.HTTPError as error:
            raise InvalidSource(f'HTTP status {error.code}') from error
        except urllib.error.URLError as error:
            raise InvalidSource(f'download failed: {error.reason}') from error
        except (TimeoutError, ConnectionError, ssl.SSLError, http.client.HTTPException) as error:
            # A failure of response.read after the headers: timeout, closed connection or incomplete body.
            raise InvalidSource(f'download failed: {error!r}') from error
        except InvalidSource:
            raise
        except ValueError as error:
            # SamePublisher raises ValueError for a redirect to another publisher.
            raise InvalidSource(str(error)) from error
        if size == 0:
            raise InvalidSource('empty file')
        if stream is not None:
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            # os.link fails if the destination appeared after the first check. No file is replaced.
            os.link(stream.name, destination)
            os.unlink(stream.name)
            stream = None
            receipt['saved_path'] = str(destination)
        return receipt
    finally:
        if stream is not None:
            stream.close()
            Path(stream.name).unlink(missing_ok=True)


ENTRY_FIELDS = ('id', 'path', 'title', 'publisher', 'edition', 'url', 'download_url', 'licence', 'sha256',
                'extraction')
MARK_FIELDS = ('status', 'reason')  # keys of the invalid source mark; an entry holds them only with the mark


def entry_record(entry):
    """The keys of ENTRY_FIELDS of entry, and the keys of MARK_FIELDS that hold a value."""
    record = {key: entry.get(key) for key in ENTRY_FIELDS}
    record.update({key: entry[key] for key in MARK_FIELDS if entry.get(key) is not None})
    return record


def sha256_file(path):
    """SHA-256 of the file at path, read in blocks."""
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        while chunk := stream.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def read_source_list(list_file):
    """The entries of the JSON Lines source list list_file, in file order. A missing file holds no entry.
    ValueError for a line that is no JSON object, an entry without id or path, or a repeated id."""
    path = Path(list_file)
    entries, seen = [], set()
    if not path.is_file():
        return entries
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f'{path} line {number}: {error}') from error
        if not isinstance(entry, dict) or not entry.get('id') or not entry.get('path'):
            raise ValueError(f'{path} line {number}: an entry needs the keys id and path')
        if entry['id'] in seen:
            raise ValueError(f"{path} line {number}: id {entry['id']} occurs twice")
        seen.add(entry['id'])
        entries.append(entry_record(entry))
    return entries


# The repository root. A file and a source list inside it get a relative path, also with '..', so that the source list
# stays valid in another clone of the repository.
ROOT = Path(__file__).resolve().parents[1]


def inside(path, folder):
    """True when the absolute form of path lies inside folder."""
    try:
        Path(path).absolute().resolve().relative_to(Path(folder).resolve())
    except ValueError:
        return False
    return True


def entry_path(list_file, entry):
    """Absolute path of the file of an entry. A relative path starts in the folder of the source list."""
    path = Path(entry['path'])
    return path if path.is_absolute() else Path(list_file).absolute().parent / path


def write_source_list(list_file, entries):
    """Write the entries as JSON Lines. The file is replaced after the full text is written to a temporary file."""
    path = Path(list_file).absolute()
    text = ''.join(json.dumps(entry_record(entry), ensure_ascii=False) + '\n' for entry in entries)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, prefix='.source-list-',
                                     delete=False) as stream:
        stream.write(text)
    os.replace(stream.name, path)


def upsert_entry(list_file, entry):
    """Add the entry, or replace the entry with the same id. Returns 'added' or 'updated'."""
    entries = read_source_list(list_file)
    for index, old in enumerate(entries):
        if old['id'] == entry['id']:
            entries[index] = entry
            write_source_list(list_file, entries)
            return 'updated'
    entries.append(entry)
    write_source_list(list_file, entries)
    return 'added'


def fetch(download_url, path, list_file, entry_id, title=None, publisher=None, edition=None, url=None,
          licence=None):
    """Download download_url to path when no file exists at path, then add or update the entry entry_id.
    Returns {action, downloaded, entry}. downloaded is True only when the call saved a new file. The entry takes the
    values that the call gives; a value that the call omits stays as in the existing entry of the same id. url takes
    download_url when the call and the existing entry give no url. A failed download (InvalidSource), a file without
    bytes or a read error (OSError) of the file gives the entry the keys status (INVALID_SOURCE) and reason; sha256 is
    then null when no readable file exists. A readable file with bytes gives an entry without both keys."""
    destination = Path(path).absolute()
    downloaded = not (destination.exists() or destination.is_symlink())
    status = reason = digest = None
    if downloaded:
        try:
            acquire(download_url, destination)
        except InvalidSource as error:
            status, reason, downloaded = INVALID_SOURCE, str(error), False
    if status is None:
        try:
            if destination.stat().st_size == 0:
                status, reason = INVALID_SOURCE, 'empty file'
            else:
                digest = sha256_file(destination)
        except OSError as error:
            status, reason = INVALID_SOURCE, f'read failed: {error.strerror or error}'
    list_dir = Path(list_file).absolute().parent
    stored = os.path.relpath(destination, list_dir)
    if stored.startswith('..') and not (inside(destination, ROOT) and inside(list_dir, ROOT)):
        stored = str(destination)
    old = next((e for e in read_source_list(list_file) if e['id'] == entry_id), {})
    given = dict(title=title, publisher=publisher, edition=edition, url=url, licence=licence)
    entry = dict(id=entry_id, path=stored, download_url=download_url, sha256=digest, status=status, reason=reason)
    entry['extraction'] = old.get('extraction')
    for key, value in given.items():
        entry[key] = value if value is not None else old.get(key)
    if entry['url'] is None:
        entry['url'] = download_url
    return dict(action=upsert_entry(list_file, entry), downloaded=downloaded, entry=entry_record(entry))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('download_url')
    parser.add_argument('--path', type=Path, required=True, help='local file; downloaded only when it is missing')
    parser.add_argument('--source-list', type=Path, required=True, metavar='FILE', help='JSON Lines source list')
    parser.add_argument('--id', required=True, help='identity of the entry in the source list')
    parser.add_argument('--title')
    parser.add_argument('--publisher')
    parser.add_argument('--edition')
    parser.add_argument('--url', help='URL of the publication page; default: DOWNLOAD_URL')
    parser.add_argument('--licence')
    args = parser.parse_args(argv)
    result = fetch(args.download_url, args.path, args.source_list, args.id, args.title, args.publisher,
                   args.edition, args.url, args.licence)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result['entry'].get('status') == INVALID_SOURCE:
        print(json.dumps({'error': f"{INVALID_SOURCE}: {result['entry']['reason']}"}), file=sys.stderr)
        sys.exit(2)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
