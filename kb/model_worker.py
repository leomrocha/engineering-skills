"""Keep the optional local models loaded, and answer requests on a Unix socket of the user.

harness/local_models.py starts this program, one process for each option, and sends it one JSON line for each request.
The program loads a model at the first request that needs it and keeps it. It ends after IDLE_SECONDS without a request,
or when a caller of the same package copy has other code. It also ends, without a request, when its program file, its
interpreter, its cache folder or its socket is absent. A new folder at the place of a deleted cache folder is another
folder: the training writes the deleted folder again. A caller of another package copy gets answers. At the socket of the earlier versions the program loads nothing and ends.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socketserver
import sys
import threading
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'kb')]

from harness import local_models

IDLE_SECONDS = 8 * 3600
# Seconds between two looks at the files that the program needs.
LOOK_SECONDS = 5
MAX_REQUEST = 1 << 20
# Seconds until a part that did not load gets another attempt.
RETRY_SECONDS = 30
EARLIER_CALLER = 'this server started before an update of its code. Start the session again to use the vector search.'


class Parts:
    """Load each part once. A second request for a part in load gets the state loading."""

    def __init__(self):
        self.lock = threading.Lock()
        self.values, self.threads, self.errors, self.seconds = {}, {}, {}, {}
        self.failed = {}        # name -> the time of the last failed load

    def get(self, name, make):
        """Return the value, or None during its load. A failed load raises ValueError until RETRY_SECONDS passed."""
        with self.lock:
            if name in self.values:
                return self.values[name]
            if name in self.errors:
                if time.monotonic() - self.failed[name] < RETRY_SECONDS:
                    raise ValueError(self.errors[name])
                del self.errors[name], self.failed[name]
                self.threads.pop(name, None)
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
                self.failed[name] = time.monotonic()
                self.errors[name] = (f'{type(error).__name__}: {error}. The interpreter is {sys.executable}. '
                                     f'The process tries again after {RETRY_SECONDS} seconds')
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
        # local_models.start makes the cache folder. An absent one was deleted before this process began its work.
        self.home = local_models.cache_folder()
        try:
            self.held = os.open(self.home, os.O_RDONLY)     # The system gives the number of an open folder to no other one.
        except OSError:
            self.held = None

    def home_stays(self):
        """The cache folder is still the folder of the start."""
        try:
            return self.held is not None and os.path.samestat(os.fstat(self.held), os.stat(self.home))
        except OSError:
            return False

    def present(self):
        """The program file, the interpreter and the cache folder exist. An upgrade or a deletion removes them."""
        return Path(__file__).is_file() and Path(sys.executable).is_file() and self.home_stays()

    def classifier(self):
        """Use matching cached weights; a request never trains a model."""
        target = local_models.cached_classifier_directory()
        return self.cached_classifier(target.name)

    def context_evidence(self, model, context):
        """Classify context separately; it never grants authority or changes text scores."""
        if not context:
            return None
        try:
            if not isinstance(context, dict):
                raise ValueError('context must be an object')
            text = json.dumps(context, ensure_ascii=False, sort_keys=True).lower()
            with model.kinds.memory_zone():
                kinds = dict(model.kinds(text).cats)
            with model.roles.memory_zone():
                disciplines = dict(model.roles(text).cats)
            return dict(state='ready', kinds=kinds, disciplines=disciplines)
        except Exception as error:
            return dict(state='failure', reason=f'{type(error).__name__}: {error}')

    def cached_classifier(self, cache_identity):
        target = local_models.cached_classifier_directory()
        if cache_identity != target.name:
            raise ValueError('classifier cache identity differs')
        def make():
            import request_model
            with self.import_lock:
                confirmed = local_models.cached_classifier_directory()
                if confirmed != target:
                    raise ValueError('classifier cache changed during load')
                spacy = request_model.import_spacy()
                return request_model.RequestModel(*(spacy.load(target / name) for name in ('kinds', 'roles')))
        return self.parts.get('classifier', make)

    def searcher(self):
        def make():
            with self.import_lock:
                import vector_index
            return vector_index.Searcher()
        return self.parts.get('vectors', make)

    def warm_search(self, row):
        """Load the vectors of one source, both sizes, and its encoder. A changed file ends the wait."""
        try:
            info = os.stat(row['index'])
            while (now := os.stat(row['index'])).st_mtime_ns == info.st_mtime_ns and now.st_ino == info.st_ino:
                searcher = self.searcher()
                if searcher is not None and searcher.search(
                        self.parts, row['index'], row['model'], int(row['size']), 'first query', limit=1,
                        full_size=row.get('full_size')) is not None:
                    return
                time.sleep(0.05 if searcher is None else 0.5)
        except (ValueError, OSError):
            pass            # the search itself gives the reason

    def answer(self, message):
        operation = message.get('operation')
        if operation == 'status':
            return dict(state='running', process=os.getpid(), loaded=self.parts.seconds, failed=self.parts.errors,
                        seconds=round(time.time() - self.started), same_code=message.get('version') == self.version)
        if operation == 'warm':
            for name in message.get('parts', []):
                {'classifier': self.classifier, 'vectors': self.searcher}[name]()
            for row in message.get('searches', []):
                threading.Thread(target=self.warm_search, args=(row,), daemon=True).start()
            return dict(state='ready')
        if operation == 'warm_cached_classifier':
            if local_models.bound_classifier_identity() is None:
                raise ValueError('cached warm requires the verified project worker')
            model = self.cached_classifier(message['cache_identity'])
            if model is None:
                return dict(state='loading')
            return dict(state='ready', cache_identity=message['cache_identity'])
        if operation == 'classify_loaded':
            with self.parts.lock:
                model = self.parts.values.get('classifier')
            if model is None:
                return dict(state='missing')
            answer = dict(state='ready', **model(str(message['text'])))
            if 'context' in message:
                answer['context_evidence'] = self.context_evidence(model, message['context'])
            return answer
        if operation == 'classify':
            model = self.classifier()
            if model is None:
                return dict(state='loading')
            answer = dict(state='ready', **model(str(message['text'])))
            if 'context' in message:
                answer['context_evidence'] = self.context_evidence(model, message['context'])
            return answer
        if operation == 'classify_v2':
            try:
                target = local_models.cached_classifier_directory()
            except (ValueError, OSError) as error:
                return dict(state='missing', reason=str(error))
            model = self.cached_classifier(target.name)
            if model is None:
                return dict(state='loading')
            text = str(message['text']).lower()
            with model.kinds.memory_zone():
                kinds = dict(model.kinds(text).cats)
            with model.roles.memory_zone():
                roles = dict(model.roles(text).cats)
            return dict(state='ready', inference_version=2, weight_identity=target.name,
                        kinds=kinds, disciplines=roles, context_evidence=self.context_evidence(model, message.get('context')))
        if operation == 'search':
            searcher = self.searcher()
            result = None if searcher is None else searcher.search(
                self.parts, message['index'], message['model'], int(message['size']), str(message['text']),
                kinds=message.get('kinds'), limit=message.get('limit'), full_size=message.get('full_size'),
                numbers=message.get('numbers', False))
            return dict(state='loading') if result is None else {'state': 'ready', **result}
        if operation == 'encode':
            searcher = self.searcher()
            vectors = None if searcher is None else searcher.encode(
                self.parts, message['model'], [str(text) for text in message['texts']])
            return dict(state='loading') if vectors is None else dict(state='ready', vectors=vectors.tolist())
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
            operation = message.get('operation')
            own = message.get('root') == str(local_models.ROOT)
            if operation == 'stop':
                answer, end = dict(state='stopped'), True
            elif operation == 'status':
                answer = worker.answer(message)
            elif Path(self.server.server_address).name == local_models.EARLIER_SOCKET:
                answer, end = dict(error=EARLIER_CALLER), True
            elif own and message.get('version') != worker.version or not worker.present():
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
                time.sleep(min(LOOK_SECONDS, idle / 4))
                if not worker.active and (time.monotonic() - worker.last > idle or not worker.present()
                                          or not path.exists()):
                    return server.end()
        threading.Thread(target=watch, daemon=True).start()
        server.serve_forever(poll_interval=0.1)
    if not worker.home_stays() and path.parent.parent == Path('/tmp'):
        shutil.rmtree(path.parent, ignore_errors=True)      # the socket folder of a long cache path that is gone


if __name__ == '__main__':
    main(sys.argv[1], float(os.environ.get('ENGINEERING_SKILLS_WORKER_IDLE', IDLE_SECONDS)))
    os._exit(0)     # loaded libraries need no cleanup, and the start lock becomes free at once
