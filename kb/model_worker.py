"""Keep the optional local models loaded, and answer requests on a Unix socket of the user.

harness/local_models.py starts this program and sends it one JSON line for each request. The program loads a model at
the first request that needs it and keeps it. It ends after IDLE_SECONDS without a request, or when a caller with other
code connects.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import socketserver
import sys
import threading
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'kb')]

from harness import local_models

IDLE_SECONDS = 8 * 3600
MAX_REQUEST = 1 << 20


class Parts:
    """Load each part once. A second request for a part in load gets the state loading."""

    def __init__(self):
        self.lock = threading.Lock()
        self.values, self.threads, self.errors, self.seconds = {}, {}, {}, {}

    def get(self, name, make):
        """Return the value, or None during its load. A failed load raises ValueError for this and later requests."""
        with self.lock:
            if name in self.values:
                return self.values[name]
            if name in self.errors:
                raise ValueError(self.errors[name])
            if name not in self.threads:
                self.threads[name] = threading.Thread(target=self.load, args=(name, make), daemon=True)
                self.threads[name].start()
        return None

    def load(self, name, make):
        started = time.monotonic()
        try:
            value = make()
        except Exception as error:
            traceback.print_exc()
            with self.lock:
                self.errors[name] = f'{type(error).__name__}: {error}'
            return
        with self.lock:
            self.values[name] = value
            self.seconds[name] = round(time.monotonic() - started, 2)


class Worker:
    def __init__(self):
        self.parts = Parts()
        self.version = local_models.code_version()
        self.last = time.monotonic()
        self.started = time.time()
        self.active = 0
        self.lock = threading.Lock()
        self.import_lock = threading.Lock()

    def classifier(self):
        def make():
            import request_model
            with self.import_lock:
                return request_model.load(local_models.cache_folder() / 'models')
        return self.parts.get('classifier', make)

    def index(self, message):
        def make():
            with self.import_lock:
                import vector_index
            return vector_index.Searcher()
        return self.parts.get('vectors', make)

    def warm_search(self, row):
        """Load the vectors of one source and its encoder."""
        try:
            while (searcher := self.index(row)) is None:
                time.sleep(0.05)
            searcher.search(self.parts, row['index'], row['model'], int(row['size']), 'first query', limit=1)
        except (ValueError, OSError):
            pass            # the search itself gives the reason

    def answer(self, message):
        operation = message.get('operation')
        if operation == 'status':
            return dict(state='running', process=os.getpid(), loaded=self.parts.seconds, failed=self.parts.errors,
                        seconds=round(time.time() - self.started), same_code=message.get('version') == self.version)
        if operation == 'warm':
            for name in message.get('parts', []):
                {'classifier': self.classifier, 'vectors': lambda: self.index({})}[name]()
            for row in message.get('searches', []):
                threading.Thread(target=self.warm_search, args=(row,), daemon=True).start()
            return dict(state='ready')
        if operation == 'classify':
            model = self.classifier()
            if model is None:
                return dict(state='loading')
            return dict(state='ready', **model(str(message['text'])))
        if operation == 'search':
            searcher = self.index(message)
            result = None if searcher is None else searcher.search(
                self.parts, message['index'], message['model'], int(message['size']), str(message['text']),
                kinds=message.get('kinds'), limit=message.get('limit'), full_size=message.get('full_size'),
                numbers=message.get('numbers', False))
            return dict(state='loading') if result is None else dict(state='ready', **result)
        if operation == 'encode':
            model, key = str(message['model']), str(message['key'])

            def make():
                with self.import_lock:
                    import embedding
                return embedding.load(model, 'cpu')
            encoder = self.parts.get('encoder|' + key, make)
            if encoder is None:
                return dict(state='loading')
            with self.lock:
                return dict(state='ready', vectors=encoder.texts([str(text) for text in message['texts']], 'query').tolist())
        raise ValueError(f'unknown operation {operation}')


class Handler(socketserver.StreamRequestHandler):
    timeout = 10

    def handle(self):
        worker = self.server.worker
        with worker.lock:
            worker.active += 1
        end = False
        try:
            line = self.rfile.readline(MAX_REQUEST)
            if not line.endswith(b'\n'):
                return
            message = json.loads(line)
            if message.get('operation') == 'stop':
                answer, end = dict(state='stopped'), True
            elif message.get('operation') != 'status' and message.get('version') != worker.version:
                answer, end = dict(state='other-version'), True
            else:
                answer = worker.answer(message)
        except (ValueError, KeyError, TypeError) as error:
            answer = dict(error=str(error) or type(error).__name__)
        except Exception as error:
            traceback.print_exc()
            answer = dict(error=f'{type(error).__name__}: {error}')
        finally:
            with worker.lock:
                worker.active -= 1
                worker.last = time.monotonic()
        try:
            self.wfile.write(json.dumps(answer, ensure_ascii=False).encode() + b'\n')
        except OSError:
            pass            # the caller stopped waiting
        if end:
            self.server.end()


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    request_queue_size = 64

    def end(self):
        """Give the socket path free first, so that the next caller starts a new process."""
        Path(self.server_address).unlink(missing_ok=True)
        threading.Thread(target=self.shutdown, daemon=True).start()


def main(path, idle=IDLE_SECONDS):
    os.umask(0o077)
    path = Path(path)
    path.unlink(missing_ok=True)      # the caller holds the start lock: no other process uses the path
    with Server(str(path), Handler) as server:
        server.worker = worker = Worker()

        def watch():
            while True:
                time.sleep(min(5, idle / 4))
                if not worker.active and time.monotonic() - worker.last > idle:
                    return server.end()
        threading.Thread(target=watch, daemon=True).start()
        server.serve_forever(poll_interval=0.1)


if __name__ == '__main__':
    main(sys.argv[1], float(os.environ.get('ENGINEERING_SKILLS_WORKER_IDLE', IDLE_SECONDS)))
    os._exit(0)     # loaded libraries need no cleanup, and the start lock becomes free at once
