"""Download one authorized publisher file when the file is missing, and record it in a JSON Lines source list.

The command downloads DOWNLOAD_URL to --path only when no file exists at --path. An existing file is never replaced
and no network call happens for it. Then the command adds or updates one entry of the source list --source-list
(one JSON object per line, one line per source file). The entry holds: id, path, title, publisher, edition, url,
download_url, licence, sha256, extraction. path is relative to the folder of the source list, or absolute. The
bound launcher writes a relative path for a file and source list within the project and an absolute path
for an external source. Supply --svn-revision NUMBER only for an authorized public svn:// file. The command
uses the local svn client in noninteractive mode with an isolated configuration and no authentication cache.
extraction is the location of the Docling extraction of the source (a DoclingDocument JSON file), relative to the
folder of the source list, or null; kb/extract.py writes it (record_extractions), and this command keeps the value of
an existing entry. The entry has the key id as identity: an entry with the same id is updated, an entry with another
id stays. No side file per source. Other commands read the list: kb/extract.py, kb/load_sources.py.
Invalid source mark: when the download fails (for example HTTP status 404), when the response or the file at --path
holds no byte, or when the command cannot read the file at --path, the command writes the entry with the keys
"status": "invalid-source" and "reason" (the cause as text, for example "HTTP status 404" or "empty file"). sha256
is then null when no readable file exists. The command prints the result and exits with code 2. A later call that
reads the file removes both keys. An entry without the mark holds neither key. No database row holds the mark.
Archive: a file whose name ends with one of ARCHIVE_SUFFIXES (.zip, .tgz, .tar.gz, .tar.bz, .tar.bz2, .7z) is an
archive. After the entry of the archive gets its sha256, the command unpacks the archive into the folder beside it
whose name is the archive name without the suffix (Loinc_2.83.zip -> Loinc_2.83/). Each regular file of the archive
becomes one entry of the source list: the id ARCHIVE_ID--MEMBER with '--' for each '/' of the member name
(member_id: A1 and rules/x.json give A1--rules--x.json), the path of the unpacked file, its sha256, the title,
publisher, edition, url, download_url and licence of the archive entry, and the keys archive (the id of the archive
entry) and member (the member name without '.' parts and empty parts). The archive entry gets the key unpacked (the
folder, stored like path). A folder member gives no entry. The command writes no file and no entry for a member with
an absolute name, a drive name, a '..' part, a link, another kind than a regular file, a name that repeats an
earlier name after Unicode NFC normalization and case folding, a parent path that is a file, or an id of an entry of
another source: the result lists it under refused with the reason, and stderr gets one line per refused member. The
exit code stays 0 for refused members. An existing unpacked file stays as it is: the command reads its sha256, and
the result gives differs true when the member has other bytes. Two members with one id (a/b.json and a--b.json): the
first member keeps the id, and each later member gets '--' and the start of the SHA-256 of its name; a later call keeps
the ids of the source list (member_ids). A member that the command cannot read gets an entry with the invalid source
mark, the reason "unpack failed: member NAME: ..." and sha256 null; the other members get their entries. An archive
that ends too early gives the members before the end. The key unpack_gaps of the archive entry lists each member that
gave no file and an early end of the archive. An archive without a readable member and with a read failure gets the
invalid source mark with the reason "unpack failed: ...". The environment holds no 7z reader:
a .7z archive gets the mark with the reason "unpack failed: no 7z reader in the environment". A member entry of an
earlier call that the call does not give again gets the mark with the reason "member absent from the archive" or
"archive is an invalid source"; the result lists it under marked_members. The keys archive, member and unpacked
appear only in the entries that hold a value for them. The optional --policy supplies a folder limit in bytes. The command sets no member count limit.
Size of the unpacked files: without --max-unpacked-bytes, the command writes no member that leaves less than
FREE_RESERVE bytes free on the disk. --max-unpacked-bytes N sets the limit of the written bytes of the call in place of
this reserve, and 0 sets no limit. The command counts the real bytes. It continues with the other members, and the
result lists each member over the limit under refused, with the limit, the written bytes, the size that the archive
states and the option. A later call with another limit writes only the absent files.
Existing file and another address: a call for the file of an entry with an equal sha256 and another DOWNLOAD_URL reads
no byte from that address. The entry keeps its values. The key other_addresses lists the given address, edition, title,
publisher, licence, language and encoding with observed false, and the result holds the text notice.
Language: --language TAG writes the key language of the entry: the BCP 47 language tag of the text of the source
(language_tag: a primary language subtag of 2 or 3 letters, then parts of 1 to 8 letters or digits, each after a '-';
the command stores the tag in lowercase). A call without --language keeps the language of the existing entry. Each
member entry of an archive takes the language of the archive entry. An entry without a language holds no key
language. The build reads the key (kb/build.py, step language-check); no code gives a source a language by default.
Encoding: --encoding NAME writes the key encoding of the entry: the encoding of a text source, for example iso8859-2.
kb/extract.py reads the file with it. A call without --encoding keeps the stored value. Each member entry of an archive
takes the value of the archive entry. An entry without a stated encoding holds no key encoding.
Supply --policy FILE outside --root DIR to enforce folder_limit_bytes and publisher holds during transfer.
The command records attempts in that policy. An HTTP 429 holds requests until an explicit host_resumed event.
Audit completeness offline with kb/acquire.py audit MANIFEST --root SOURCE_FOLDER. See audit --help.
Usage: uv run python -B kb/acquire.py DOWNLOAD_URL --path FILE --source-list FILE --id ID [--title TEXT]
       [--publisher TEXT] [--edition TEXT] [--url PUBLICATION_URL] [--licence TEXT] [--language TAG] [--encoding NAME]
"""
import argparse
import datetime
import hashlib
import http.client
import json
import os
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
import re
import ssl
import shutil
import stat
import subprocess
import sys
from threading import Timer
import tarfile
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib

LIMIT = 64 * 1024**2
FREE_RESERVE = 1024**3  # free bytes of the disk that an unpack without --max-unpacked-bytes leaves
INVALID_SOURCE = 'invalid-source'  # value of the key status of an entry whose file code cannot download or read


class InvalidSource(ValueError):
    """The download of a source failed or gave no byte. The message is the reason of the invalid source mark."""


class SamePublisher(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, url):
        target, asked = urllib.parse.urlsplit(url), urllib.parse.urlsplit(req.full_url)
        if target.scheme != 'https' or target.netloc != asked.netloc:
            # The user name, the password, the query, the fragment and a parameter after a semicolon of the path can hold a
            # secret, so the reason leaves them out.
            path = re.sub(r'(?:;|%3B)[^/]*', '', target.path, flags=re.I)
            shown = urllib.parse.urlunsplit((target.scheme, target.netloc.rpartition('@')[2], path, '', ''))
            raise ValueError(f'the publisher {asked.netloc} redirects to {shown}. The permission of the owner covers only '
                             f'https://{asked.netloc}, so the download of this source stops')
        return super().redirect_request(req, fp, code, msg, headers, url)


def acquire(url, save=None, *, guard=None):
    """Stream the response into a SHA-256 digest.

    With save, the bytes also go to a temporary file in the directory of save.
    The temporary file becomes save only after the full response passes the checks.
    An existing save path is never replaced. On failure no file remains.
    InvalidSource when the publisher answers with an HTTP error status, when the connection fails, when a redirect
    leaves the publisher (the message names the new address), when the response exceeds LIMIT or when the response holds no byte.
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
    if guard:
        guard.before_transfer(url)
    stream = None
    try:
        if destination is not None:
            stream = tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.acquire-', delete=False)
        try:
            with urllib.request.build_opener(SamePublisher).open(url, timeout=30) as response:
                if guard:
                    length = response.headers.get('Content-Length')
                    if length and length.isdecimal():
                        guard.check(int(length))
                digest = hashlib.sha256()
                size = 0
                while chunk := response.read(65536):
                    if guard:
                        guard.reserve(len(chunk), transfer=True)
                    size += len(chunk)
                    if size > LIMIT:
                        raise InvalidSource('publication exceeds pilot limit')
                    digest.update(chunk)
                    if stream is not None:
                        stream.write(chunk)
                advertised = response.headers.get('Content-Length')
                if getattr(response, 'status', None) == 206 or response.headers.get('Content-Range'):
                    raise InvalidSource(f'partial response: {size} bytes received')
                if advertised is not None and (not advertised.isdecimal() or int(advertised) != size):
                    raise InvalidSource(f'incomplete transfer: {size} bytes received, {advertised} advertised')
                receipt = dict(url=response.url, sha256=digest.hexdigest(), bytes=size,
                               content_type=response.headers.get_content_type(),
                               retrieved=datetime.datetime.now(datetime.timezone.utc).isoformat())
        except urllib.error.HTTPError as error:
            if guard:
                guard.http_status = error.code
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


def svn_download(url, revision, destination, expected_sha256=None, *, guard=None):
    """Fetch one public file at its operative and peg revision. Never publish partial bytes."""
    if not destination.parent.is_dir():
        raise ValueError('save directory missing')
    if guard:
        guard.before_transfer(url)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.acquire-') as work:
        temporary = Path(work) / 'source'
        args = ['svn', 'cat', '--non-interactive', '--no-auth-cache', '--config-dir', work,
                '--config-option', 'config:auth:password-stores=', '--ignore-keywords',
                '--revision', str(revision), '--', f'{url}@{revision}']
        try:
            process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL,
                                       env={'HOME': work, 'PATH': os.environ.get('PATH', os.defpath)})
        except OSError as exc:
            raise InvalidSource('cannot launch local svn client') from exc
        with process:
            timer = Timer(30, process.kill)
            timer.start()
            size = 0
            try:
                with temporary.open('xb') as stream:
                    while chunk := process.stdout.read(65536):
                        if guard:
                            guard.reserve(len(chunk), transfer=True)
                        size += len(chunk)
                        if size > LIMIT:
                            raise InvalidSource('publication exceeds pilot limit')
                        stream.write(chunk)
                    stream.flush()
                    os.fsync(stream.fileno())
                if process.wait():
                    raise InvalidSource(f'svn cat failed (exit {process.returncode})')
                if not size:
                    raise InvalidSource('empty file')
                if expected_sha256 and sha256_file(temporary) != expected_sha256:
                    raise InvalidSource('SVN download differs from the recorded digest')
                os.link(temporary, destination)
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()


def check_svn_request(url, revision):
    target = urllib.parse.urlsplit(url)
    if (target.scheme != 'svn' or not target.hostname or '@' in target.netloc or not target.path.strip('/')
            or target.query or target.fragment or any(c.isspace() or ord(c) < 32 for c in url)):
        raise ValueError('expected a public svn:// file URL without credentials, query or fragment')
    if type(revision) is not int or revision < 1:
        raise ValueError('supply --svn-revision with a positive repository revision')


SVN_FIELDS = ('svn_revision', 'svn_retrieved', 'acquisition_failures')
ENTRY_FIELDS = ('id', 'path', 'title', 'publisher', 'edition', 'url', 'download_url', 'licence', 'sha256',
                'extraction')
MARK_FIELDS = ('status', 'reason')  # keys of the invalid source mark; an entry holds them only with the mark
ARCHIVE_FIELDS = ('archive', 'member', 'unpacked', 'unpack_gaps')  # keys of an archive entry and of its member entries
ADDRESS_FIELDS = ('other_addresses',)  # addresses that a call gave for an existing file: no byte comes from them
TEXT_FIELDS = ('encoding',)  # the encoding of a text source; an entry holds it only with a value (kb/extract.py)
LANGUAGE_FIELDS = ('language',)  # the language tag of the text of the source; an entry holds it only with a value
# Shape of a BCP 47 language tag: a primary language subtag of 2 or 3 letters (ISO 639, for example fr or und), then
# parts of 1 to 8 letters or digits, each after a '-' (RFC 5646 section 2.1).
LANGUAGE_TAG = re.compile(r'[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*')


def language_tag(text):
    """The language tag text in lowercase. ValueError for a text that does not have the shape of LANGUAGE_TAG."""
    if not isinstance(text, str) or not LANGUAGE_TAG.fullmatch(text):
        raise ValueError(f'language {text!r}: give a BCP 47 language tag, for example fr or en-gb')
    return text.lower()


def entry_record(entry, *, preserve_unknown=False):
    """The acquisition fields of an entry, and optional opaque fields for an identical upsert."""
    record = {key: entry.get(key) for key in ENTRY_FIELDS}
    record.update({key: entry[key] for key in (MARK_FIELDS + ARCHIVE_FIELDS + ADDRESS_FIELDS + LANGUAGE_FIELDS
                                               + TEXT_FIELDS + SVN_FIELDS)
                   if entry.get(key) is not None})
    if preserve_unknown:
        known = set(ENTRY_FIELDS + MARK_FIELDS + ARCHIVE_FIELDS + ADDRESS_FIELDS + LANGUAGE_FIELDS + TEXT_FIELDS
                    + SVN_FIELDS)
        record.update({key: value for key, value in entry.items() if key not in known})
    return record


def text_encoding_name(text):
    """The name text of an encoding. ValueError when Python has no text decoder of this name."""
    try:
        ''.encode(text)
    except (LookupError, UnicodeError) as error:
        raise ValueError(f'encoding {text!r}: no text decoder has this name, for example utf-8 or iso8859-2') from error
    return text


def sha256_file(path):
    """SHA-256 of the file at path, read in blocks."""
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        while chunk := stream.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def read_source_list(list_file):
    """The entries of the JSON Lines source list list_file, in file order. A missing file holds no entry.
    Preserve unknown metadata. ValueError for a line that is no JSON object, an entry without id or path, or a repeated id."""
    path = Path(list_file)
    raw_lines = path.read_bytes().splitlines() if path.is_file() else []
    return _parse_source_lines(path, raw_lines, preserve_unknown=True)[0]


def _parse_source_lines(path, raw_lines, *, preserve_unknown=False):
    """Parse one source-list byte snapshot and return entries plus their physical line indexes."""
    entries, seen, line_by_id = [], set(), {}
    for number, raw_line in enumerate(raw_lines, 1):
        line = raw_line.decode('utf-8')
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
        entries.append(entry_record(entry, preserve_unknown=preserve_unknown))
        line_by_id[entry['id']] = number - 1
    return entries, line_by_id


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
    text = ''.join(json.dumps(entry_record(entry, preserve_unknown=True), ensure_ascii=False) + '\n'
                   for entry in entries)
    _atomic_write_source_bytes(path, text.encode('utf-8'))


def _atomic_write_source_bytes(path, contents):
    """Atomically replace a source list with complete UTF-8 bytes."""
    with tempfile.NamedTemporaryFile('wb', dir=path.parent, prefix='.source-list-', delete=False) as stream:
        stream.write(contents)
    os.replace(stream.name, path)


def upsert_entry(list_file, entry):
    """Add the entry, or replace the entry with the same id. Returns 'added' or 'updated'."""
    return upsert_entries(list_file, [entry])[0]


@contextmanager
def source_list_lock(list_file):
    """Hold the exclusive lock of the folder of the source list. The lock leaves no file and ends with the process."""
    import fcntl
    folder = os.open(Path(list_file).absolute().parent, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        yield
    finally:
        os.close(folder)


def upsert_entries(list_file, new_entries, *, guard=None):
    """Add each entry, or replace the entry with the same id, in one write of the source list under source_list_lock.
    Returns one action per entry: 'added' or 'updated'."""
    path = Path(list_file).absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    with source_list_lock(path):
        return _upsert_entries(path, new_entries, guard)


def _upsert_entries(path, new_entries, guard):
    raw_lines = path.read_bytes().splitlines(keepends=True) if path.is_file() else []
    entries, line_by_id = _parse_source_lines(path, raw_lines, preserve_unknown=True)
    by_id = {entry['id']: entry for entry in entries}
    line_ending = next((b'\r\n' if line.endswith(b'\r\n') else b'\n' if line.endswith(b'\n')
                        else b'\r' for line in raw_lines if line.endswith((b'\n', b'\r'))), b'\n')
    actions = []
    for submitted in new_entries:
        entry = entry_record(submitted)
        entry_id = entry['id']
        if entry_id in by_id:
            previous = by_id[entry_id]
            identical_source = bool(previous.get('sha256')) \
                and previous.get('sha256') == entry.get('sha256')
            if not identical_source:
                # Preserve the original replacement semantics when bytes differ or cannot be compared.
                merged = entry
            else:
                merged = dict(previous)
                for key, value in entry.items():
                    if key in ENTRY_FIELDS and key not in ('id', 'path', 'download_url', 'sha256') \
                            and value is None and merged.get(key) is not None:
                        # A missing optional value means "leave the registered metadata alone".
                        continue
                    else:
                        merged[key] = value
                for key in MARK_FIELDS:
                    if key in submitted and submitted[key] is None:
                        merged.pop(key, None)
            by_id[entry_id] = merged
            row_number = line_by_id[entry_id]
            original = raw_lines[row_number]
            ending = '\r\n' if original.endswith(b'\r\n') else '\n' if original.endswith(b'\n') \
                else '\r' if original.endswith(b'\r') else ''
            raw_lines[row_number] = (json.dumps(entry_record(merged, preserve_unknown=identical_source),
                                                ensure_ascii=False) + ending).encode('utf-8')
            actions.append('updated')
        else:
            merged = entry
            by_id[entry_id] = merged
            if raw_lines and not raw_lines[-1].endswith((b'\n', b'\r')):
                raw_lines[-1] += line_ending
            raw_lines.append((json.dumps(merged, ensure_ascii=False) + line_ending.decode('ascii')).encode('utf-8'))
            line_by_id[entry_id] = len(raw_lines) - 1
            actions.append('added')
    path.parent.mkdir(parents=True, exist_ok=True)
    if guard and guard.limit is not None and inside(path, guard.root):
        if _occupied(guard.root) + sum(map(len, raw_lines)) > guard.limit:
            raise ValueError('source folder allowance cannot fit the temporary source list')
    _atomic_write_source_bytes(path, b''.join(raw_lines))
    return actions


def stored_path(destination, list_file):
    """The value of the key path for the file destination: relative to the folder of the source list, or absolute
    when the file or the source list lies outside the repository root and the relative path starts with '..'."""
    destination = Path(destination).absolute()
    list_dir = Path(list_file).absolute().parent
    stored = os.path.relpath(destination, list_dir)
    binding = os.environ.get('ENGINEERING_SKILLS_BINDING')
    if binding:
        project = Path(binding).resolve().parent.parent
        return stored if inside(destination, project) and inside(list_dir, project) else str(destination)
    if stored.startswith('..') and not (inside(destination, ROOT) and inside(list_dir, ROOT)):
        stored = str(destination)
    return stored


ARCHIVE_SUFFIXES = ('.tar.bz2', '.tar.bz', '.tar.gz', '.tgz', '.zip', '.7z')  # longest suffix first
# Read failures of an archive or of a member. zlib.error is no OSError.
READ_ERRORS = (zipfile.BadZipFile, tarfile.TarError, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError)


class UnpackFailed(ValueError):
    """The archive cannot be read. The message is the reason of the invalid source mark."""


def archive_suffix(path):
    """The archive suffix of the file name of path (lowercase match), or None."""
    name = Path(path).name.lower()
    return next((suffix for suffix in ARCHIVE_SUFFIXES if name.endswith(suffix) and len(name) > len(suffix)), None)


def unpack_folder(archive):
    """The folder of the unpacked files: the archive name without its suffix, beside the archive."""
    archive = Path(archive)
    return archive.with_name(archive.name[:-len(archive_suffix(archive))])


def member_parts(name):
    """The path parts of the member name, or the reason to refuse the member."""
    text = name.replace('\\', '/')
    if '\x00' in text:
        return None, 'name holds a NUL character'
    if text.startswith('/'):
        return None, 'absolute name'
    if len(text) > 1 and text[1] == ':':
        return None, 'drive name'
    parts = [part for part in PurePosixPath(text).parts if part not in ('', '.')]
    if '..' in parts:
        return None, "name holds a '..' part"
    if not parts:
        return None, 'empty name'
    return parts, None


def archive_members(archive):
    """Yield (name, kind, open_member, size) for each member of the archive. kind is 'file', 'folder', 'link' or
    'other'. open_member() returns a binary stream of a member of kind 'file'. size: the byte count that the archive
    states. UnpackFailed for an archive that the
    environment cannot read."""
    suffix = archive_suffix(archive)
    try:
        if suffix == '.zip':
            with zipfile.ZipFile(archive) as bundle:
                for info in bundle.infolist():
                    mode = info.external_attr >> 16
                    if info.is_dir():
                        kind = 'folder'
                    elif stat.S_ISLNK(mode):
                        kind = 'link'
                    elif stat.S_IFMT(mode) in (0, stat.S_IFREG):  # 0: the archive gives no file type
                        kind = 'file'
                    else:
                        kind = 'other'
                    yield info.filename, kind, (lambda info=info: bundle.open(info)), info.file_size
        elif suffix == '.7z':
            raise UnpackFailed('no 7z reader in the environment')
        else:
            with tarfile.open(archive, 'r:*') as bundle:
                for member in bundle:
                    if member.isdir():
                        kind = 'folder'
                    elif member.issym() or member.islnk():
                        kind = 'link'
                    elif member.isfile():
                        kind = 'file'
                    else:
                        kind = 'other'
                    yield member.name, kind, (lambda member=member: bundle.extractfile(member)), member.size
    except UnpackFailed:
        raise
    except READ_ERRORS as error:
        raise UnpackFailed(str(error) or type(error).__name__) from error


def write_member(stream, destination, *, guard=None, limit=None):
    """Write the bytes of stream to destination through a temporary file in its folder; return the sha256.
    os.link fails when the destination appeared meanwhile: no file is replaced."""
    digest = hashlib.sha256()
    temporary = tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.unpack-', delete=False)
    try:
        with temporary:
            while chunk := stream.read(65536):
                digest.update(chunk)
                if guard:
                    guard.reserve(len(chunk), unpack=True)
                if limit:
                    limit.reserve(len(chunk))
                temporary.write(chunk)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.link(temporary.name, destination)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    return digest.hexdigest()


LONGEST_ID = 200  # bytes of a member ID; a file name of 255 bytes then also holds each suffix of the build


def member_id(archive_id, member):
    """The source-list id of a member: the archive id, '--' and the member name with '--' for each '/'.
    The build uses an id as a file name: the id holds no '/'. Example: A1 and rules/x.json give A1--rules--x.json. An
    id above LONGEST_ID bytes ends early, and '--' with the start of the SHA-256 of the member name follows."""
    text = f"{archive_id}--{member.replace('/', '--')}"
    raw = text.encode('utf-8')
    if len(raw) <= LONGEST_ID:
        return text
    digest = hashlib.sha256(member.encode('utf-8')).hexdigest()[:12]
    return f"{raw[:LONGEST_ID - 14].decode('utf-8', errors='ignore')}--{digest}"


def _disk_key(text):
    """One key per name on a disk that ignores case or Unicode normalization (APFS, NTFS)."""
    return unicodedata.normalize('NFC', text).casefold()


def member_ids(archive_id, members, entries):
    """{member: id} of the members of one archive. A member of the source-list entries entries keeps its id. Another
    member gets member_id, and '--' with the start of the SHA-256 of its name when another member of the archive has
    that id."""
    ids = {entry['member']: entry['id'] for entry in entries if entry.get('archive') == archive_id and entry.get('member')}
    taken = {_disk_key(value) for value in ids.values()}
    for member in members:
        if member in ids:
            continue
        base = ids[member] = member_id(archive_id, member)
        digest, length = hashlib.sha256(member.encode('utf-8')).hexdigest(), 12
        while _disk_key(ids[member]) in taken:
            ids[member] = f'{base}--{digest[:length]}'
            length += 4
        taken.add(_disk_key(ids[member]))
    return ids


def member_digest(stream):
    """SHA-256 of the bytes of stream."""
    digest = hashlib.sha256()
    while chunk := stream.read(65536):
        digest.update(chunk)
    return digest.hexdigest()


class _UnpackLimit:
    """The limit of the bytes that one unpack writes: maximum bytes, no limit for 0, or for None the bytes that leave
    FREE_RESERVE bytes free on the disk of folder."""

    def __init__(self, folder, maximum=None):
        self.folder, self.maximum, self.written = folder, None if maximum is None else _byte_count(maximum), 0

    def fits(self, length):
        if self.maximum is None:
            return shutil.disk_usage(self.folder).free - length >= FREE_RESERVE
        return not self.maximum or self.written + length <= self.maximum

    def reserve(self, length):
        if not self.fits(length):
            raise _OverLimit
        self.written += length

    def reason(self, size):
        limit = (f'the {FREE_RESERVE} bytes that stay free on the disk ({shutil.disk_usage(self.folder).free} bytes '
                 'are free)' if self.maximum is None else f'the limit of {self.maximum} bytes for this call')
        return (f'no file written: the member exceeds {limit}. The archive states {size} bytes for the member. The call '
                f'wrote {self.written} bytes of other members. The option --max-unpacked-bytes N sets the limit, and 0 '
                'sets no limit')


def unpack(archive, *, guard=None, max_bytes=None):
    """Unpack the archive into unpack_folder(archive). Returns (folder, files, refused, gaps). files lists
    {member, path, sha256, written, differs} for each regular file: written is False for a file that existed,
    differs is True when that file has other bytes than the member, and None when the member cannot be read. A member
    that the environment cannot read and that has no file on disk has sha256 None and the key reason. refused lists
    {member, reason}. gaps lists the texts of the unread members and of an early end of the archive. max_bytes:
    _UnpackLimit. UnpackFailed for an archive with a read failure and without a file."""
    folder = unpack_folder(archive)
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise UnpackFailed(f'unpack folder is no plain folder: {folder}')
    folder.mkdir(exist_ok=True)
    limit = _UnpackLimit(folder, max_bytes)
    files, refused, gaps, seen, last = [], [], [], set(), None
    members = archive_members(archive)
    while True:
        try:
            name, kind, open_member, size = next(members)
        except StopIteration:
            break
        except UnpackFailed as error:
            if last is None:
                raise
            gaps.append(f'the archive ends after member {last}: {error}. The members after it are unknown')
            break
        last = name
        if kind == 'folder':
            continue
        parts, reason = member_parts(name)
        key = _disk_key('/'.join(parts)) if parts else None
        if reason is None and kind == 'link':
            reason = 'link member'
        elif reason is None and kind == 'other':
            reason = 'member is no regular file'
        elif reason is None and key in seen:
            reason = 'repeated member name'
        if reason is not None:
            refused.append(dict(member=name, reason=reason))
            continue
        member = '/'.join(parts)
        seen.add(key)
        destination = folder.joinpath(*parts)
        # resolve() follows an existing link of a parent folder: the check runs before mkdir creates a folder.
        if not inside(destination, folder):
            refused.append(dict(member=name, reason='path leaves the unpack folder'))
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
        except (FileExistsError, NotADirectoryError):
            refused.append(dict(member=name, reason='a parent path is a file'))
            continue
        if destination.is_symlink() or (destination.exists() and not destination.is_file()):
            refused.append(dict(member=name, reason='existing path is no regular file'))
            continue
        prior, written = guard.remaining if guard else None, limit.written
        existed = destination.exists()
        try:
            if not existed and not limit.fits(size):
                raise _OverLimit
            with open_member() as stream:
                if existed:
                    digest = sha256_file(destination)
                    files.append(dict(member=member, path=destination, sha256=digest, written=False,
                                      differs=member_digest(stream) != digest))
                else:
                    files.append(dict(member=member, path=destination, written=True, differs=False,
                                      sha256=write_member(stream, destination, guard=guard, limit=limit)))
        except _OverLimit:
            limit.written = written
            if guard:
                guard.remaining = prior
            refused.append(dict(member=member, reason=limit.reason(size)))
            gaps.append(f'member {member}: {limit.reason(size)}')
        except _MemberAllowance as error:
            guard.remaining, limit.written = prior, written
            refused.append(dict(member=member, reason=str(error), allowance_exceeded=True))
        except READ_ERRORS as error:
            limit.written = written
            if guard:
                guard.remaining = prior
            cause = f'member {name}: {error}' if str(error) else f'member {name}: {type(error).__name__}'
            if existed:
                gaps.append(f'{cause}. The file on disk stays, and a comparison with the member is absent')
                files.append(dict(member=member, path=destination, sha256=sha256_file(destination), written=False,
                                  differs=None))
            else:
                gaps.append(f'{cause}. The member gave no file')
                files.append(dict(member=member, path=destination, sha256=None, written=False, differs=None,
                                  reason=cause))
    unread = next((item['reason'] for item in files if 'reason' in item), None)
    if not any(item['sha256'] for item in files) and (unread or any(gap.startswith('the archive ends') for gap in gaps)):
        raise UnpackFailed(unread or gaps[-1])
    return folder, files, refused, gaps


def _byte_count(number):
    if type(number) is not int or number < 0:
        raise ValueError('expected a nonnegative byte count')
    return number


def _attempts(manifest):
    paused, transferred = set(), 0
    for attempt in manifest.get('attempts', []):
        host = urllib.parse.urlsplit(attempt['url']).hostname
        if not host:
            raise ValueError('expected a publisher URL')
        transferred += _byte_count(attempt['bytes'])
        if attempt.get('http_status') == 429:
            paused.add(host)
        elif attempt.get('host_resumed') is True:
            paused.discard(host)
    return paused, transferred


def _occupied(root):
    def failed(error):
        raise error
    size = 0
    for folder, _, names in os.walk(root, onerror=failed):
        for name in names:
            info = (Path(folder) / name).lstat()
            if stat.S_ISREG(info.st_mode):
                size += info.st_size
    return size


class _OverLimit(UnpackFailed):
    """An archive member exceeds the limit of the unpacked bytes (_UnpackLimit)."""


class _MemberAllowance(UnpackFailed):
    """An archive member exceeds the remaining folder bytes."""


class _Allowance:
    """Reserve each new file against the remaining folder bytes under the folder lock."""

    def __init__(self, root, manifest):
        self.root = root
        self.limit = manifest.get('folder_limit_bytes')
        self.remaining = None if self.limit is None else _byte_count(self.limit) - _occupied(root)
        self.paused, _ = _attempts(manifest)
        self.received = 0
        self.http_status = None
        self.started = False

    def before_transfer(self, url):
        if urllib.parse.urlsplit(url).hostname in self.paused:
            raise ValueError('host on HTTP 429 hold, record host_resumed before retry')
        if self.remaining is not None and self.remaining <= 0:
            raise ValueError('no source folder allowance available')
        self.started = True

    def check(self, length, *, unpack=False):
        if self.remaining is not None and length > self.remaining:
            error = _MemberAllowance if unpack else InvalidSource
            raise error('source folder allowance exceeded')

    def reserve(self, length, *, transfer=False, unpack=False):
        if transfer:
            self.received += length
        self.check(length, unpack=unpack)
        if self.remaining is not None:
            self.remaining -= length


def fetch(download_url, path, list_file, entry_id, title=None, publisher=None, edition=None, url=None,
          licence=None, language=None, svn_revision=None, *, policy=None, root=None, max_unpacked_bytes=None,
          encoding=None):
    """Supply --policy FILE and --root DIR to enforce the audit manifest at acquisition time.

    The caller stores the policy and attempt history outside the measured source
    folder. A 429 pauses future requests to that publisher until an explicit
    host_resumed event. Files already on disk remain available for local work.
    max_unpacked_bytes: the limit of the written bytes of an archive (_UnpackLimit).
    encoding: the encoding of a text source, written into the key encoding of the entry.
    """
    args = (download_url, path, list_file, entry_id, title, publisher, edition, url, licence,
            language, svn_revision)
    if policy is None and root is None:
        return _fetch(*args, max_unpacked_bytes=max_unpacked_bytes, encoding=encoding)
    if policy is None or root is None:
        raise ValueError('supply --root and --policy together')
    import fcntl
    root, policy = Path(root).resolve(strict=True), Path(policy).absolute()
    if (not root.is_dir() or not inside(path, root) or inside(policy, root)
            or policy.is_symlink() or policy.resolve() in (Path(list_file).resolve(), Path(path).resolve())):
        raise ValueError('keep the source under --root and a separate policy outside --root')
    fd = os.open(root / '.acquire.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = policy.read_bytes()
        manifest = json.loads(before)
        guard = _Allowance(root, manifest)
        try:
            return _fetch(*args, guard=guard, max_unpacked_bytes=max_unpacked_bytes, encoding=encoding)
        finally:
            if guard.started:
                attempt = dict(url=download_url, bytes=guard.received)
                if guard.http_status is not None:
                    attempt['http_status'] = guard.http_status
                manifest.setdefault('attempts', []).append(attempt)
                if policy.read_bytes() != before:
                    raise ValueError('policy changed during transfer, reconcile attempt before retry')
                _atomic_write_source_bytes(policy, (json.dumps(manifest, ensure_ascii=False) + '\n').encode())


def _check_svn_receipt(old, download_url, svn_revision, digest=False):
    """ValueError when a call for download_url and svn_revision cannot replace the stored entry old: one of the two is an SVN
    retrieval and the other is another retrieval, or digest (of the present file, False: not read) differs."""
    if svn_revision is None:
        if old.get('svn_revision') is not None:
            raise ValueError('use a separate source ID for an alternative download')
    elif old.get('sha256'):
        if (old.get('svn_revision'), old.get('download_url')) != (svn_revision, download_url):
            raise ValueError('use a separate source ID and destination for another SVN revision or URL')
        if digest is not False and digest != old['sha256']:
            raise ValueError('SVN file does not match the recorded digest; preserve the earlier record')


def _fetch(download_url, path, list_file, entry_id, title=None, publisher=None, edition=None, url=None,
          licence=None, language=None, svn_revision=None, *, guard=None, max_unpacked_bytes=None, encoding=None):
    """Download download_url to path when no file exists at path, then add or update the entry entry_id.
    Returns {action, downloaded, entry}. downloaded is True only when the call saved a new file. The entry takes the
    values that the call gives; a value that the call omits stays as in the existing entry of the same id. language:
    a BCP 47 language tag (language_tag), or None; each member entry of an archive takes the language of the entry.
    ValueError for a language without the shape of a tag, before the download. url takes
    download_url when the call and the existing entry give no url. A failed download (InvalidSource), a file without
    bytes or a read error (OSError) of the file gives the entry the keys status (INVALID_SOURCE) and reason; sha256 is
    then null when no readable file exists. A readable file with bytes gives an entry without both keys."""
    language = language_tag(language) if language is not None else None
    encoding = text_encoding_name(encoding) if encoding is not None else None
    destination = Path(path).absolute()
    downloaded = not (destination.exists() or destination.is_symlink())
    existing = {e['id']: e for e in read_source_list(list_file)}
    old = existing.get(entry_id, {})
    if svn_revision is not None or download_url.lower().startswith('svn:'):
        check_svn_request(download_url, svn_revision)
        _check_svn_receipt(old, download_url, svn_revision)
        if not downloaded and not old.get('sha256'):
            raise ValueError('existing file lacks a matching SVN retrieval record')
    else:
        _check_svn_receipt(old, download_url, svn_revision)
    status = reason = digest = None
    if downloaded:
        try:
            if svn_revision is None:
                acquire(download_url, destination, guard=guard)
            else:
                svn_download(download_url, svn_revision, destination, old.get('sha256'), guard=guard)
        except InvalidSource as error:
            if svn_revision and old.get('sha256'):
                raise ValueError(f'SVN retry failed: {error}; retained the previous receipt') from error
            status, reason, downloaded = INVALID_SOURCE, str(error), False
    if status is None:
        try:
            if destination.stat().st_size == 0:
                status, reason = INVALID_SOURCE, 'empty file'
            else:
                digest = sha256_file(destination)
        except OSError as error:
            status, reason = INVALID_SOURCE, f'read failed: {error.strerror or error}'
    _check_svn_receipt(old, download_url, svn_revision, digest)
    unpacked = unpack_error = None
    if status is None and archive_suffix(destination):
        try:
            unpacked = unpack(destination, guard=guard, max_bytes=max_unpacked_bytes)
        except UnpackFailed as error:
            unpack_error = error
    listing = Path(list_file).absolute()
    listing.parent.mkdir(parents=True, exist_ok=True)
    with source_list_lock(listing):
        # Another call can change the source list during the download: the new entries start from its present content.
        existing = {e['id']: e for e in read_source_list(listing)}
        old = existing.get(entry_id, {})
        _check_svn_receipt(old, download_url, svn_revision, digest)
        stored = stored_path(destination, list_file)
        given = dict(title=title, publisher=publisher, edition=edition, url=url, licence=licence, language=language,
                     encoding=encoding)
        notice, addresses, stored_url = None, list(old.get('other_addresses') or []), old.get('download_url')
        if not downloaded and digest and digest == old.get('sha256') and stored_url and stored_url != download_url:
            # The bytes come from the stored address: the entry keeps the address and the edition of these bytes.
            address = dict({key: value for key, value in dict(download_url=download_url, **given).items()
                            if value is not None}, observed=False)
            if address not in addresses:
                addresses.append(address)
            notice = (f"The file {destination.name} exists, and its bytes come from {stored_url} (edition "
                      f"{old.get('edition') or 'not stated'}). The command did not read {download_url} (edition "
                      f"{edition or 'not stated'}). The equality of the two files is unknown. The entry {entry_id} keeps its "
                      'address and its edition, and other_addresses lists the other address. A file of another address has '
                      'its own --path and --id.')
            others = [f"{key} {value!r} (entry: {old.get(key) or 'not stated'})" for key, value in given.items()
                      if key not in ('url', 'edition') and value is not None and value != old.get(key)]
            if others:
                notice += (f" The call gives these values with the other address, and the entry does not take them: "
                           f"{', '.join(others)}.")
            download_url, given = stored_url, dict.fromkeys(given)
        addresses = [address for address in addresses if address['download_url'] != download_url]
        entry = dict(id=entry_id, path=stored, download_url=download_url, sha256=digest, status=status, reason=reason)
        if addresses:
            entry['other_addresses'] = addresses
        if svn_revision:
            entry['svn_revision'] = svn_revision
            if status is None:
                entry['svn_retrieved'] = (datetime.datetime.now(datetime.timezone.utc).isoformat()
                                          if downloaded else old.get('svn_retrieved'))
            failures = list(old.get('acquisition_failures', []))
            if old.get('status') == INVALID_SOURCE:
                failure = {key: old[key] for key in ('download_url', 'svn_revision', 'reason') if key in old}
                if failure not in failures:
                    failures.append(failure)
            if failures:
                entry['acquisition_failures'] = failures
        entry['extraction'] = old.get('extraction')
        for key, value in given.items():
            entry[key] = value if value is not None else old.get(key)
        if entry['url'] is None:
            entry['url'] = download_url
        members, refused, missing = [], [], []
        if status is None and archive_suffix(destination):
            if unpack_error:
                entry.update(status=INVALID_SOURCE, reason=f'unpack failed: {unpack_error}')
            else:
                folder, files, refused, gaps = unpacked
                entry['unpacked'] = stored_path(folder, list_file)
                entry['unpack_gaps'] = gaps or None
                ids = member_ids(entry_id, [item['member'] for item in files], existing.values())
                for item in files:
                    new_id = ids[item['member']]
                    other = existing.get(new_id, {})
                    if other and other.get('archive') != entry_id:
                        refused.append(dict(member=item['member'], reason=f'id {new_id} belongs to another entry'))
                        continue
                    members.append(dict(
                        id=new_id, path=stored_path(item['path'], list_file), title=entry['title'],
                        publisher=entry['publisher'], edition=entry['edition'], url=entry['url'],
                        download_url=download_url, licence=entry['licence'], sha256=item['sha256'],
                        extraction=other.get('extraction'), archive=entry_id, member=item['member'],
                        language=entry['language'], encoding=entry['encoding'], written=item['written'], differs=item['differs'],
                        status=INVALID_SOURCE if 'reason' in item else None,
                        reason=f"unpack failed: {item['reason']}" if 'reason' in item else None))
        # A member entry of an earlier unpack that this call does not give again gets the invalid source mark.
        given_ids = {m['id'] for m in members}
        refusals = {item['member']: item['reason'] for item in refused}
        for old_member in existing.values():
            if old_member.get('archive') == entry_id and old_member['id'] not in given_ids:
                reason = ('archive is an invalid source' if entry.get('status') else
                          refusals.get(old_member.get('member'), 'member absent from the archive'))
                missing.append(dict(old_member, status=INVALID_SOURCE, reason=reason))
        actions = _upsert_entries(listing, [entry] + members + missing, guard)
    result = dict(action=actions[0], downloaded=downloaded, entry=entry_record(entry))
    if 'unpacked' in entry:
        result['members'] = [dict(id=m['id'], action=action, written=m['written'], differs=m['differs'])
                             for m, action in zip(members, actions[1:])]
        result['refused'] = refused
        for item, member in zip(result['members'], members):
            if member['reason']:
                item['reason'] = member['reason']
    if notice:
        result['notice'] = notice
    if missing:
        result['marked_members'] = [m['id'] for m in missing]
    return result


def audit_acquisition(manifest, root):
    """Compare publisher parts against local files. This command never contacts a publisher.

    Supply a JSON object with parts (id, url, path relative to root, expected bytes
    and/or sha256). Optionally include pages for a PDF, dimensions_px for an image,
    or original=false for a provisional rendition. Use access=restricted or
    metadata-only when the publication itself remains unavailable. Record attempts
    in order with url, bytes and optional http_status. HTTP 429 pauses that host
    until the caller supplies an explicit host_resumed event.
    """
    root = Path(root).resolve(strict=True)
    parts = manifest['parts']
    if not root.is_dir() or not isinstance(parts, list) or not parts:
        raise ValueError('supply the source folder and a non-empty inventory')
    seen, results = set(), []
    paused, transferred = _attempts(manifest)
    for part in parts:
        identity, url = part['id'], part['url']
        if not isinstance(identity, str) or not identity.strip() or identity in seen:
            raise ValueError('missing or duplicate part ID')
        if not urllib.parse.urlsplit(url).hostname:
            raise ValueError('expected a publisher URL')
        seen.add(identity)
        issues = []
        record = dict(id=identity, url=url, issues=issues)
        results.append(record)
        if part.get('access', 'available') != 'available':
            issues.append(str(part['access']))
            continue
        if part.get('original', True) is not True:
            issues.append('original rendition requires verification')
        if not part.get('path'):
            issues.append('missing file')
            continue
        path = root / part['path']
        if Path(part['path']).is_absolute() or not inside(path, root):
            raise ValueError('expected a path under the supplied source folder')
        record['path'] = part['path']
        if path.suffix == '.part':
            issues.append('partial file')
        try:
            if not path.is_file():
                issues.append('missing file')
                continue
            record.update(bytes=path.stat().st_size, sha256=sha256_file(path))
            if not record['bytes']:
                issues.append('empty file')
            if 'bytes' in part and _byte_count(part['bytes']) != record['bytes']:
                issues.append('byte count mismatch')
            if 'sha256' in part and part['sha256'] != record['sha256']:
                issues.append('digest mismatch')
            if 'bytes' not in part and 'sha256' not in part:
                issues.append('missing publisher length or digest')
            if 'pages' in part or path.suffix.lower() == '.pdf':
                import pypdfium2 as pdfium
                with pdfium.PdfDocument(path) as document:
                    record['pages'] = len(document)
                if part.get('pages') != record['pages']:
                    issues.append('publisher page count missing or different')
            if 'dimensions_px' in part:
                from PIL import Image
                with Image.open(path) as image:
                    record['dimensions_px'] = list(image.size)
                    image.verify()
                if record['dimensions_px'] != part['dimensions_px']:
                    issues.append('image dimensions differ')
        except (OSError, ValueError, RuntimeError, ImportError, SyntaxError) as error:
            issues.append(f'cannot verify file: {error}')
    for part in results:
        part['complete'] = not part['issues']
        part['retry_held'] = not part['complete'] and urllib.parse.urlsplit(part['url']).hostname in paused
    occupied = _occupied(root)
    allowance = manifest.get('folder_limit_bytes')
    return dict(parts=results, complete=all(p['complete'] for p in results), paused_hosts=sorted(paused),
                transferred_bytes=transferred, folder_bytes=occupied,
                within_budget=None if allowance is None else occupied <= _byte_count(allowance),
                remaining_bytes=None if allowance is None else allowance - occupied)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['audit']:
        audit = argparse.ArgumentParser(description=audit_acquisition.__doc__)
        audit.add_argument('manifest', type=Path)
        audit.add_argument('--root', type=Path, required=True)
        args = audit.parse_args(argv[1:])
        result = audit_acquisition(json.loads(args.manifest.read_text(encoding='utf-8')), args.root)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result['complete'] and result['within_budget'] is not False else 2
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('download_url')
    parser.add_argument('--policy', type=Path, help='audit manifest outside --root, records attempts and 429 holds')
    parser.add_argument('--root', type=Path, help='source folder for the policy folder_limit_bytes')
    parser.add_argument('--svn-revision', type=int, help='public svn:// file at this positive revision')
    parser.add_argument('--path', type=Path, required=True, help='local file; downloaded only when it is missing')
    parser.add_argument('--source-list', type=Path, required=True, metavar='FILE', help='JSON Lines source list')
    parser.add_argument('--id', required=True, help='identity of the entry in the source list')
    parser.add_argument('--title')
    parser.add_argument('--publisher')
    parser.add_argument('--edition')
    parser.add_argument('--url', help='URL of the publication page; default: DOWNLOAD_URL')
    parser.add_argument('--licence')
    parser.add_argument('--language', metavar='TAG',
                        help='BCP 47 language tag of the text of the source, for example fr; written into the key '
                             'language of the entry')
    parser.add_argument('--encoding', metavar='NAME',
                        help='encoding of a text source, for example iso8859-2; written into the key encoding of the '
                             'entry')
    parser.add_argument('--max-unpacked-bytes', type=int, metavar='N',
                        help='limit of the bytes that the unpack of an archive writes; 0: no limit; default: the bytes '
                             f'that leave {FREE_RESERVE} bytes free on the disk')
    args = parser.parse_args(argv)
    result = fetch(args.download_url, args.path, args.source_list, args.id, args.title, args.publisher,
                   args.edition, args.url, args.licence, args.language, args.svn_revision, policy=args.policy, root=args.root,
                   max_unpacked_bytes=args.max_unpacked_bytes, encoding=args.encoding)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    for item in result.get('refused', []):
        print(json.dumps({'refused': item}, ensure_ascii=False), file=sys.stderr)
    for text in result['entry'].get('unpack_gaps') or []:
        print(json.dumps({'gap': text}, ensure_ascii=False), file=sys.stderr)
    if 'notice' in result:
        print(json.dumps({'notice': result['notice']}, ensure_ascii=False), file=sys.stderr)
    if any(item.get('allowance_exceeded') for item in result.get('refused', [])):
        return 2
    if result['entry'].get('status') == INVALID_SOURCE:
        print(json.dumps({'error': f"{INVALID_SOURCE}: {result['entry']['reason']}"}), file=sys.stderr)
        sys.exit(2)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
