"""Instruments: clocks, processor counters, sampled memory of a process tree, input and output counters.

macOS gives the processes, the resident memory and the storage counters through libproc. Linux gives them through
/proc. Another system gives no value, and each caller then records the state unsupported.
"""
import ctypes
import ctypes.util
import os
from pathlib import Path
import resource
import sys
import time

MAC, LINUX = sys.platform == 'darwin', sys.platform.startswith('linux')
PGRP_ONLY, PPID_ONLY, RUSAGE_V2 = 2, 6, 2
_lib = ctypes.CDLL(ctypes.util.find_library('proc') or '/usr/lib/libproc.dylib') if MAC else None


def _list_pids(kind, ident):
    size = 256
    while True:
        buffer = (ctypes.c_int * size)()
        count = max(_lib.proc_listpids(kind, ident, buffer, ctypes.sizeof(buffer)), 0) // ctypes.sizeof(ctypes.c_int)
        if count < size:
            return [pid for pid in buffer[:count] if pid]
        size *= 2


def _mac_usage(pid):
    """(resident bytes, storage bytes read, storage bytes written) of one process, or None after its end."""
    buffer = (ctypes.c_uint64 * 64)()
    if _lib.proc_pid_rusage(pid, RUSAGE_V2, ctypes.byref(buffer)):
        return None
    return buffer[8], buffer[18], buffer[19]


def _linux_parents():
    parents = {}
    for entry in os.scandir('/proc'):
        if entry.name.isdigit():
            try:
                tail = Path(entry.path, 'stat').read_text().rsplit(')', 1)[1].split()
                parents.setdefault(int(tail[1]), []).append(int(entry.name))
            except (OSError, IndexError, ValueError):
                continue
    return parents


def tree(pid):
    """The process, its descendants and the members of its process group."""
    if MAC:
        children = lambda parent: _list_pids(PPID_ONLY, parent)  # noqa: E731
        found, queue = {pid}, [pid, *(item for item in _list_pids(PGRP_ONLY, pid) if item != pid)]
    elif LINUX:
        parents = _linux_parents()
        children = lambda parent: parents.get(parent, [])  # noqa: E731
        found, queue = {pid}, [pid]
    else:
        return set()
    while queue:
        parent = queue.pop()
        found.add(parent)
        queue += [child for child in children(parent) if child not in found]
    return found


def resident(pid):
    if MAC:
        usage = _mac_usage(pid)
        return usage[0] if usage else None
    if LINUX:
        try:
            return int(Path(f'/proc/{pid}/statm').read_text().split()[1]) * os.sysconf('SC_PAGE_SIZE')
        except (OSError, IndexError, ValueError):
            return None
    return None


def tree_memory(pid):
    """(sum of resident bytes at this moment, count of processes), or None when no process answers."""
    values = [value for value in map(resident, tree(pid)) if value]
    return (sum(values), len(values)) if values else None


def storage_bytes():
    """(bytes read, bytes written) of this process at the storage layer, or None without a counter."""
    if MAC:
        usage = _mac_usage(os.getpid())
        return usage[1:] if usage else None
    if LINUX:
        try:
            rows = dict(line.split(': ') for line in Path('/proc/self/io').read_text().splitlines())
            return int(rows['read_bytes']), int(rows['write_bytes'])
        except (OSError, KeyError, ValueError):
            return None
    return None


def high_water():
    """Kernel maximum of the resident memory of this process, in bytes."""
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if MAC else value * 1024


class Counters:
    """Counters of the worker process around one call."""

    def __enter__(self):
        self.resident = resident(os.getpid())
        self.io = storage_bytes()
        self.usage = self._usage()
        self.started = time.perf_counter()
        return self

    @staticmethod
    def _usage():
        rows = [resource.getrusage(kind) for kind in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
        return {name: sum(getattr(row, name) for row in rows)
                for name in ('ru_utime', 'ru_stime', 'ru_minflt', 'ru_majflt', 'ru_inblock', 'ru_oublock')}

    def __exit__(self, *_):
        self.elapsed = time.perf_counter() - self.started
        usage, io = self._usage(), storage_bytes()
        self.usage = {name: usage[name] - self.usage[name] for name in usage}
        self.user, self.system = self.usage['ru_utime'], self.usage['ru_stime']
        self.io = tuple(after - before for after, before in zip(io, self.io)) if io and self.io else None
        self.peak = high_water()

    def rows(self):
        """(metric, value or None, reason, method) for each counter."""
        missing = 'this system has no counter for the value'
        reads, writes = self.io or (None, None)
        total = self.user + self.system
        return [
            ('time.run', self.elapsed, '', 'perf_counter'), ('cpu.user', self.user, '', 'getrusage'),
            ('cpu.system', self.system, '', 'getrusage'), ('cpu.total', total, '', 'getrusage'),
            ('cpu.utilization', total / self.elapsed if self.elapsed else None, 'elapsed time is 0', 'getrusage'),
            ('memory.peak_process', self.peak, '', 'getrusage'),
            ('memory.over_baseline', None if self.resident is None else max(self.peak - self.resident, 0), missing,
             'getrusage'),
            ('memory.faults_minor', self.usage['ru_minflt'], '', 'getrusage'),
            ('memory.faults_major', self.usage['ru_majflt'], '', 'getrusage'),
            ('io.read_blocks', self.usage['ru_inblock'], '', 'getrusage'),
            ('io.write_blocks', self.usage['ru_oublock'], '', 'getrusage'),
            ('io.read_bytes', reads, missing, 'proc_pid_rusage' if MAC else '/proc/self/io'),
            ('io.write_bytes', writes, missing, 'proc_pid_rusage' if MAC else '/proc/self/io')]


class Sampler:
    """Largest sum of resident memory over a process tree. The caller calls sample() at each interval."""

    def __init__(self, pid):
        self.pid, self.started = pid, time.monotonic()
        self.peak = self.count = self.processes = 0
        self.at = None

    def sample(self):
        found = tree_memory(self.pid)
        if not found:
            return 0
        total, processes = found
        self.count += 1
        self.processes = max(self.processes, processes)
        if total > self.peak:
            self.peak, self.at = total, time.monotonic() - self.started
        return total


def clock_facts():
    """Resolution of the clocks, and the smallest step that this computer shows between two reads."""
    def step(read):
        best = None
        for _ in range(200):
            first = second = read()
            while second == first:
                second = read()
            best = second - first if best is None else min(best, second - first)
        return best
    info = time.get_clock_info('perf_counter')
    return dict(perf_counter=dict(implementation=info.implementation, resolution_s=info.resolution,
                                  smallest_step_s=step(time.perf_counter)),
                process_time=dict(resolution_s=time.get_clock_info('process_time').resolution,
                                  smallest_step_s=step(time.process_time)),
                getrusage=dict(unit_s=1e-6))


def load():
    """Load averages of 1, 5 and 15 minutes, or None."""
    try:
        return [round(value, 2) for value in os.getloadavg()]
    except OSError:
        return None
