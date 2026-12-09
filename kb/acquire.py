"""Hash one authorized publisher response. Optionally save its bytes to a new local file."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import urllib.parse
import urllib.request

LIMIT = 64 * 1024**2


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
        with urllib.request.build_opener(SamePublisher).open(url, timeout=30) as response:
            digest = hashlib.sha256()
            size = 0
            while chunk := response.read(65536):
                size += len(chunk)
                if size > LIMIT:
                    raise ValueError('publication exceeds pilot limit')
                digest.update(chunk)
                if stream is not None:
                    stream.write(chunk)
            receipt = dict(url=response.url, sha256=digest.hexdigest(), bytes=size,
                           content_type=response.headers.get_content_type(),
                           retrieved=datetime.datetime.now(datetime.timezone.utc).isoformat())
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


def write_record(receipt, requested_url, licence=None):
    """Write the acquisition record next to the saved file: <saved file>.acquisition.json.

    It holds the receipt, `download_url` (the URL requested) and `licence` (null when not given).
    kb/extract.py reads `licence` and `download_url` from this file.
    """
    record = dict(receipt, download_url=requested_url, licence=licence)
    path = Path(receipt['saved_path'] + '.acquisition.json')
    path.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    return str(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    parser.add_argument('--save', type=Path, help='new local file for the response bytes; an existing file is never replaced')
    parser.add_argument('--licence', help='licence of the publication; written to the acquisition record with --save')
    args = parser.parse_args(argv)
    receipt = acquire(args.url, args.save)
    if args.save is not None:
        receipt['record_path'] = write_record(receipt, args.url, args.licence)
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
