"""Object that a suite receives: folders, clocks, counters and child processes of one attempt."""
from contextlib import contextmanager
import os
from pathlib import Path
import random
import subprocess
import sys
import threading
import time

from .model import COMPUTED, OBSERVED, UNAVAILABLE, Observation, need
from .suite import ROOT


class Context:
    def __init__(self, folder, shared, evidence, *, seed, repetition=1, phase='run', cache='cold', metrics=None):
        self.root = ROOT                    # repository or installed runtime; read only
        self.folder = Path(folder)          # empty folder of this attempt; score sees its content
        self.shared = Path(shared)          # output of prepare; an attempt reads it and never writes it
        self.evidence_folder = Path(evidence)
        self.seed = seed
        self.random = random.Random(seed)
        self.repetition = repetition
        self.phase = phase                  # prepare, setup, warmup, run or score
        self.cache = cache                  # cold: first use in this process; warm: after the warm-ups
        self.observations = []
        self.metrics = metrics              # identifiers of the metric dictionary; None accepts each metric
        self._local = threading.local()     # each thread nests its own operations
        self._lock = threading.Lock()
        self._serial = {}

    @property
    def _stack(self):
        if not hasattr(self._local, 'stack'):
            self._local.stack = []
        return self._local.stack

    def observe(self, metric, value, *, state=OBSERVED, reason='', method='', numerator=None, denominator=None,
                evidence='', process='worker', operation=''):
        """Record one value. The runner drops no observation; warm-up values stay out of the results."""
        need(self.metrics is None or metric in self.metrics, f'metric {metric} has no entry in the metric dictionary')
        if self.phase == 'warmup':
            return
        self.observations.append(Observation(
            metric=metric, value=value, state=state, reason=reason, method=method, numerator=numerator,
            denominator=denominator, evidence=evidence, process=process,
            operation=operation or (self._stack[-1] if self._stack else self.phase),
            parent=self._stack[-2] if len(self._stack) > 1 else ''))

    def missing(self, metric, reason, state=UNAVAILABLE):
        """Record that a value is absent, with the reason."""
        self.observe(metric, None, state=state, reason=reason)

    def rate(self, metric, numerator, denominator, **options):
        """Record a rate with its raw counters. A denominator of 0 gives an unavailable value."""
        if denominator:
            self.observe(metric, numerator / denominator, state=COMPUTED, numerator=numerator,
                         denominator=denominator, **options)
        else:
            self.observe(metric, None, state=UNAVAILABLE, reason='the denominator is 0', numerator=numerator,
                         denominator=denominator)

    @contextmanager
    def time(self, operation):
        """Time one operation as metric time.operation. Operations nest; a child never adds to its parent twice."""
        with self._lock:
            serial = self._serial[operation] = self._serial.get(operation, 0) + 1
        self._stack.append(f'{operation}#{serial}')
        started = time.perf_counter()
        try:
            yield
        finally:
            elapsed = time.perf_counter() - started
            self.observe('time.operation', elapsed, method='perf_counter')
            self._stack.pop()

    def launch(self, args, *, timeout=None, env=None, cwd=None, input=None):
        """Run a child process, count it and time it. Return the CompletedProcess with text output.
        The child compiles its Python files as an ordinary call of the launcher does: it reads no compiled file of
        the worker and writes none."""
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', **(env or {}))
        environment.pop('PYTHONPYCACHEPREFIX', None)
        with self.time('child-process'):
            self.observe('work.commands', 1, method='context counter')
            return subprocess.run([str(item) for item in args], cwd=cwd or self.folder, input=input,
                                  capture_output=True, text=True, timeout=timeout,
                                  env=environment)

    def eng_sk(self, *args, **options):
        """Run the public launcher of this runtime with the current interpreter."""
        return self.launch([sys.executable, '-B', self.root / 'scripts/eng_sk.py', *args], **options)

    def evidence(self, name, data):
        """Save a file that proves a value. Return the path to put into evidence fields."""
        need(Path(name).name == name, 'name an evidence file without a folder')
        self.evidence_folder.mkdir(parents=True, exist_ok=True)
        path = self.evidence_folder / name
        path.write_bytes(data if isinstance(data, bytes) else str(data).encode())
        return f'evidence/{self.evidence_folder.name}/{name}'
