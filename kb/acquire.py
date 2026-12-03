"""Hash one authorized publisher response without retaining its bytes."""
import datetime
import hashlib
import json
import sys
import urllib.parse
import urllib.request


class SamePublisher(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, url):
        target = urllib.parse.urlsplit(url)
        if target.scheme != 'https' or target.netloc != urllib.parse.urlsplit(req.full_url).netloc:
            raise ValueError('review cross-publisher redirect separately')
        return super().redirect_request(req, fp, code, msg, headers, url)


def acquire(url):
    target = urllib.parse.urlsplit(url)
    if target.scheme != 'https' or target.username or target.password:
        raise ValueError('expected authorized HTTPS publication')
    with urllib.request.build_opener(SamePublisher).open(url, timeout=30) as response:
        digest = hashlib.sha256()
        size = 0
        while chunk := response.read(65536):
            size += len(chunk)
            if size > 64 * 1024**2:
                raise ValueError('publication exceeds pilot limit')
            digest.update(chunk)
        return dict(url=response.url, sha256=digest.hexdigest(), bytes=size,
                    content_type=response.headers.get_content_type(),
                    retrieved=datetime.datetime.now(datetime.timezone.utc).isoformat())


if __name__ == '__main__':
    print(json.dumps(acquire(sys.argv[1]), indent=2))
