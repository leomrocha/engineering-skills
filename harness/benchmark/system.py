"""Record of the computer and the software of a run. The record holds no host name, user name, serial number,
network address or private path."""
from datetime import datetime
import importlib.metadata
import json
import locale
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import subprocess
import sys

from . import instruments
from .model import digest
from .suite import ROOT
from kb.database import open_database

LIBRARIES = ('numpy', 'scipy', 'rdflib', 'owlrl', 'pypdfium2', 'openpyxl', 'pyarrow', 'docling', 'spacy',
             'en-core-web-md', 'fr-core-news-md', 'torch', 'transformers', 'onnxruntime', 'mcp')
VISIBLE_ENV = ('PYTHONHASHSEED', 'PYTHONOPTIMIZE', 'PYTHONMALLOC', 'OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS',
               'VECLIB_MAXIMUM_THREADS', 'MKL_NUM_THREADS', 'TOKENIZERS_PARALLELISM', 'LC_ALL', 'LANG')
SOURCE_FOLDERS = ('harness', 'kb', 'scripts', 'benchmarks', 'contracts', 'skills', 'profiles')
SOURCE_SUFFIXES = {'.py', '.json', '.sql', '.md', '.jsonl', '.txt', '.html', '.js', '.css'}


def command(*args, timeout=10):
    """Standard output of a read-only system command, or None."""
    if not shutil.which(args[0]):
        return None
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def sysctl(name):
    return command('sysctl', '-n', name) if instruments.MAC else None


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def whole(value):
    return int(value) if value and str(value).isdigit() else None


def hardware():
    if instruments.MAC:
        disk = command('diskutil', 'info', '/') or ''
        solid = re.search(r'Solid State:\s*(\w+)', disk)
        protocol = re.search(r'Protocol:\s*(.+)', disk)
        power, battery = command('pmset', '-g') or '', command('pmset', '-g', 'batt') or ''
        low = re.search(r'lowpowermode\s+(\d)', power)
        gpu = command('system_profiler', 'SPDisplaysDataType', '-json', timeout=20)
        try:
            cards = [dict(model=item.get('sppci_model'), cores=whole(item.get('sppci_cores')))
                     for item in json.loads(gpu)['SPDisplaysDataType']] if gpu else None
        except (ValueError, KeyError):
            cards = None
        return dict(
            processor=sysctl('machdep.cpu.brand_string'), model=sysctl('hw.model'),
            physical_cores=whole(sysctl('hw.physicalcpu')), logical_cores=os.cpu_count(),
            performance_cores=whole(sysctl('hw.perflevel0.physicalcpu')),
            efficiency_cores=whole(sysctl('hw.perflevel1.physicalcpu')), memory_bytes=whole(sysctl('hw.memsize')),
            storage=dict(solid_state=solid and solid[1] == 'Yes', protocol=protocol and protocol[1].strip()),
            accelerators=cards, power=dict(low_power_mode=low and low[1] == '1',
                                           source='battery' if 'Battery Power' in battery else
                                           'external' if 'AC Power' in battery else None),
            virtual_machine=sysctl('kern.hv_vmm_present') == '1')
    info = read('/proc/cpuinfo') or ''
    name = re.search(r'model name\s*:\s*(.+)', info)
    pairs = set(zip(re.findall(r'physical id\s*:\s*(\d+)', info), re.findall(r'core id\s*:\s*(\d+)', info)))
    memory = re.search(r'MemTotal:\s*(\d+) kB', read('/proc/meminfo') or '')
    disks = {path.parent.parent.name: (read(path) == '0') for path in Path('/sys/block').glob('*/queue/rotational')
             if not path.parent.parent.name.startswith(('loop', 'ram', 'zram'))} if instruments.LINUX else {}
    cards = command('nvidia-smi', '--query-gpu=name,memory.total,driver_version', '--format=csv,noheader')
    return dict(processor=name and name[1], model=None, physical_cores=len(pairs) or None, logical_cores=os.cpu_count(),
                memory_bytes=int(memory[1]) * 1024 if memory else None,
                storage=dict(solid_state=all(disks.values()) if disks else None, protocol=None),
                accelerators=[dict(zip(('model', 'memory', 'driver'), map(str.strip, line.split(','))))
                              for line in cards.splitlines()] if cards else None,
                power=dict(governor=read('/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor')),
                virtual_machine=' hypervisor' in info)


def limits():
    affinity = sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None
    return dict(affinity_cores=len(affinity) if affinity else None,
                cpu_quota=read('/sys/fs/cgroup/cpu.max'), memory_quota=read('/sys/fs/cgroup/memory.max'),
                container=Path('/.dockerenv').exists() or Path('/run/.containerenv').exists())


def swap_used():
    """Bytes of swap in use, or None."""
    if instruments.MAC:
        found = re.search(r'used = ([\d.]+)([KMG])', sysctl('vm.swapusage') or '')
        return int(float(found[1]) * 1024 ** ('KMG'.index(found[2]) + 1)) if found else None
    rows = dict(re.findall(r'(Swap\w+):\s*(\d+) kB', read('/proc/meminfo') or ''))
    return (int(rows['SwapTotal']) - int(rows['SwapFree'])) * 1024 if {'SwapTotal', 'SwapFree'} <= set(rows) else None


def libraries():
    found = {}
    for name in LIBRARIES:
        try:
            found[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            found[name] = None
    return found


def source_digest():
    """Digest of the program and text files that can change a result. It covers changes that no commit holds."""
    rows = []
    for folder in SOURCE_FOLDERS:
        for path in (ROOT / folder).rglob('*'):
            if path.suffix in SOURCE_SUFFIXES and '__pycache__' not in path.parts and path.is_file():
                rows.append([path.relative_to(ROOT).as_posix(), digest(path.read_bytes())])
    return digest(sorted(rows)), len(rows)


def revision():
    """Identity of the program under test. An installed copy has no Git data and uses its package version."""
    package = json.loads((ROOT / 'engineering-package.json').read_text())['version']
    value, count = source_digest()
    found = dict(package_version=package, commit=None, local_changes=None, source_digest=value, source_files=count,
                 kind='installed')
    if (ROOT / '.git').exists():
        commit = command('git', '-C', str(ROOT), 'rev-parse', 'HEAD')
        status = command('git', '-C', str(ROOT), 'status', '--porcelain', '--', *SOURCE_FOLDERS)
        found.update(commit=commit, local_changes=len(status.splitlines()) if status is not None else None,
                     kind='checkout')
    found['label'] = found['commit'][:7] if found['commit'] else 'v' + package
    return found


def software():
    with open_database(':memory:') as db:
        options = sorted(row[0] for row in db.execute('PRAGMA compile_options'))
    db.close()
    lock = ROOT / 'uv.lock'
    uv = command('uv', '--version')
    return dict(python=platform.python_version(), implementation=platform.python_implementation(),
                compiler=platform.python_compiler(), uv=uv.split()[1] if uv else None, sqlite=sqlite3.sqlite_version,
                sqlite_options=options, lock_digest=digest(lock.read_bytes()) if lock.is_file() else None,
                libraries=libraries(), locale='.'.join(filter(None, locale.getlocale())) or 'C',
                utc_offset=datetime.now().astimezone().strftime('%z'),
                environment={name: os.environ[name] for name in VISIBLE_ENV if name in os.environ},
                project_variables=sorted(name for name in os.environ if name.startswith('ENG_SK_')))


def record():
    return dict(
        system=platform.system(), release=platform.release(), version=platform.mac_ver()[0] or None,
        architecture=platform.machine(), hardware=hardware(), limits=limits(), software=software(),
        clocks=instruments.clock_facts(),
        not_measured={
            'accelerator time and memory': 'no unprivileged counter is in use',
            'energy': 'no unprivileged counter exists; the benchmark derives no energy from a processor rating',
            'file opens': 'the system gives no counter for one process without a trace',
            'cold storage': 'the benchmark never clears the cache of the operating system, so it makes no claim on it',
            'network traffic': 'the worker refuses each connection to another computer'})


def fingerprint(value):
    """Fields that must agree before two runs share a time or memory comparison."""
    hardware_ = value.get('hardware') or {}
    return dict(system=value.get('system'), release=value.get('release'), architecture=value.get('architecture'),
                **{name: hardware_.get(name) for name in ('processor', 'model', 'physical_cores', 'memory_bytes')},
                python=(value.get('software') or {}).get('python'))


if __name__ == '__main__':
    json.dump(record(), sys.stdout, indent=1)
