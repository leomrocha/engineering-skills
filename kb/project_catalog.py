"""Discover authorized project knowledge bases without copying them."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

from resource_store import parse_json

SQLITE = b'SQLite format 3\0'
SQLITE_SUFFIXES = {'.db','.sqlite','.sqlite3'}
EXTERNAL_SUFFIXES = {'.ttl','.nt','.nq','.trig','.rdf','.bz2','.sqlite','.sqlite3','.db'}
NAMED_SUFFIXES = tuple(sorted(SQLITE_SUFFIXES | EXTERNAL_SUFFIXES))


def project_binding(project):
    control = project/'.engineering-skills'
    if control.is_symlink() or (control.exists() and not control.is_dir()):
        raise ValueError('project binding directory must be direct')
    return control/'data.json'


def read_project_data(owner_file):
    if not owner_file.exists() and not owner_file.is_symlink():
        return {}
    if owner_file.is_symlink() or not owner_file.is_file():
        raise ValueError('project data.json must be a regular file')
    data = parse_json(owner_file.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.keys() - {'data_root','catalog','inputs','download_root','providers'}:
        raise ValueError('invalid project data.json fields')
    paths = [v for k,v in data.items() if k not in {'inputs','providers'}]
    inputs = data.get('inputs', [])
    if not isinstance(inputs, list) or any(not isinstance(v,str) or not v.strip() for v in paths+inputs):
        raise ValueError('project data.json requires nonempty paths')
    return data


def roots(project, data):
    yield project/'kb', 'local', False
    if data.get('download_root'):
        yield project/data['download_root'], 'downloaded', False
    for location in data.get('inputs', []):
        yield project/location, 'explicit', True


def paths_under(directory, group, *, inspect_headers=True):
    def failed(error):
        errors.append((Path(error.filename), str(error.strerror)))
    errors = []
    for folder, subdirs, files in os.walk(directory, followlinks=False, onerror=failed):
        base = Path(folder)
        subdirs[:] = sorted(child for child in subdirs if not (base/child).is_symlink())
        if not inspect_headers:     # only the name selects such a file, so the other names need no look at the disk
            files = [label for label in files if label.casefold().endswith(NAMED_SUFFIXES)]
        for label in sorted(files):
            path = base/label
            if path.is_symlink():
                continue
            if not inspect_headers:
                suffix = path.suffix.casefold()
                if suffix in SQLITE_SUFFIXES:
                    yield path, None
                elif group == 'downloaded' and suffix in EXTERNAL_SUFFIXES:
                    yield path, 'no installed query adapter for this downloaded file format'
                continue
            try:
                if not stat.S_ISREG(path.stat().st_mode):
                    continue
                with path.open('rb') as source:
                    recognized = source.read(len(SQLITE)) == SQLITE
            except OSError:
                if path.suffix.casefold() in SQLITE_SUFFIXES:
                    yield path, 'cannot read discovered database'
                continue
            if recognized or path.suffix.casefold() in SQLITE_SUFFIXES:
                yield path, None
            elif group == 'downloaded' and path.suffix.casefold() in EXTERNAL_SUFFIXES:
                yield path, 'no installed query adapter for this downloaded file format'
    yield from errors


def discovery(project, data, *, inspect_headers=True):
    """Yield contained direct paths and explicit failures in a deterministic order."""
    for path,group,explicit in roots(project,data):
        path = path.absolute()
        if path.is_symlink() or path.resolve() != path:
            if explicit or path.exists():
                yield path,group,'use a direct file or directory without symbolic links or ..'
        elif path.is_dir():
            for file,error in paths_under(path,group,inspect_headers=inspect_headers):
                yield file,group,error
        elif path.is_file() and explicit:
            yield path,group,None
        elif explicit:
            yield path,group,'project source is unavailable'


def locator(project, path):
    return path.relative_to(project).as_posix() if path.is_relative_to(project) else str(path)


def source_name(project, path):
    ref = locator(project,path)
    identity = hashlib.sha256(ref.encode()).hexdigest()[:16]
    label = re.sub(r'[^a-z0-9]+','-',path.stem.casefold()).strip('-')[:32] or 'source'
    return f'project.{label}.{identity}'


def authorized_private(project, path):
    if project is None or not path.is_relative_to(project) or path.is_symlink() or path.resolve() != path:
        return False
    st = path.stat()
    binding = project_binding(project)
    references = roots(project,read_project_data(binding))
    return st.st_uid == os.getuid() and not (st.st_mode & 0o077) and any(
        p == path or (p.is_dir() and not p.is_symlink() and path.is_relative_to(p))
        for p,_,_ in references if p.resolve() == p)


def write_project_file(owner_file, change):
    """Replace one JSON file of the project control directory in one step. The caller owns project authorization.

    change() runs with the lock of the directory and returns (result, new content). Content None leaves the file unchanged.
    The function returns this pair."""
    import fcntl

    owner_file.parent.mkdir(mode=0o700,exist_ok=True)
    lock = os.open(owner_file.parent/'catalog.lock',os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR,0o600)
    with os.fdopen(lock,'w') as owned:
        fcntl.flock(owned,fcntl.LOCK_EX)
        result, data = change()
        if data is None:
            return result, data
        with NamedTemporaryFile(mode='w',dir=owner_file.parent,encoding='utf-8') as staging:
            json.dump(data,staging,indent=2,sort_keys=True)
            staging.write('\n')
            staging.flush()
            os.fsync(staging.fileno())
            ready = Path(staging.name+'.ready')
            try:
                os.link(staging.name,ready)
                os.replace(ready,owner_file)
            finally:
                ready.unlink(missing_ok=True)
        fd = os.open(owner_file.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return result, data


def add_path(project, candidate):
    """Store a project path reference once. The caller owns project authorization."""
    project = project.resolve(strict=True)
    candidate = (project/candidate).absolute()
    if candidate.resolve() != candidate or candidate.is_symlink():
        raise ValueError('use a direct file or directory without symbolic links or ..')
    if not (candidate.is_dir() or candidate.is_file()):
        raise ValueError('source is not an existing regular file or directory')
    owner_file = project_binding(project)

    def change():
        data = read_project_data(owner_file)
        name = locator(project,candidate)
        inputs = data.get('inputs', [])
        if name in inputs:
            return dict(path=name, added=False), None
        return dict(path=name, added=True), {**data, 'inputs': [*inputs,name]}
    return write_project_file(owner_file,change)[0]
