"""Discover authorized project knowledge bases without copying them."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import NamedTemporaryFile

from one_database import project_graph_path, readable_database
from resource_store import read_json

SQLITE = b'SQLite format 3\0'
SQLITE_SUFFIXES = {'.db','.sqlite','.sqlite3'}
EXTERNAL_SUFFIXES = {'.ttl','.nt','.nq','.trig','.rdf','.bz2','.sqlite','.sqlite3','.db'}
NAMED_SUFFIXES = tuple(sorted(SQLITE_SUFFIXES | EXTERNAL_SUFFIXES))


def current_project():
    """The project of the command: the one of ENGINEERING_SKILLS_BINDING, else the working directory."""
    binding = os.environ.get('ENGINEERING_SKILLS_BINDING')
    return Path(binding).resolve().parent.parent if binding else Path.cwd().resolve()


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
    data = read_json(owner_file, 'project data.json')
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
        subdirs[:] = sorted(child for child in subdirs
                            if not (base/child).is_symlink() and not project_graph_path(base/child))
        if not inspect_headers:     # only the name selects such a file, so the other names need no look at the disk
            files = [label for label in files if label.casefold().endswith(NAMED_SUFFIXES)]
        for label in sorted(files):
            path = base/label
            if path.is_symlink() or project_graph_path(path):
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
        if project_graph_path(path):
            continue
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


ONTOLOGY_TABLES = {'kb_entity','kb_fact','src_source_passage'}


def without_ontology(path):
    """The reason why a file is no knowledge base of the improvement loop, or None. The read makes and changes no file."""
    try:
        with readable_database(path) as db:
            absent = ONTOLOGY_TABLES - {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.Error as error:
        return f'SQLite cannot read the file: {error}'
    return 'the file has no ontology tables: ' + ', '.join(sorted(absent)) if absent else None


def project_targets(project):
    """The knowledge bases of a project that its improvement loop can change, in the form of tools/improvement-loop/targets.json.

    kbs and targets hold each SQLite file inside the project with the ontology tables, one time. The alias of the catalogue
    names it, else the name of the discovery. left_out names each other alias with its reason. The aliases of the package stand
    in no list. The function writes nothing, contacts no server and opens no knowledge base outside the project."""
    from collection_store import read_storage, routes
    from mcp_catalog import CANONICAL_FILE, mini_file, read_config

    project = Path(project).resolve(strict=True)
    data = read_project_data(project_binding(project))
    canonical = read_config(CANONICAL_FILE)
    base = project/data['data_root'] if 'data_root' in data else None
    shipped = {path.resolve() for name in canonical.values() if base for path in (base/name,mini_file(base/name))}
    config = project/data['catalog'] if 'catalog' in data else None
    aliases = {name: Path(os.path.abspath(config.parent/file)) for name,file in read_config(config).items()} if config else {}
    kbs, targets, left_out, seen = [], [], [], {}

    def leave(name, reason):
        left_out.append(dict(name=name,reason=reason))

    def add(name, path):
        real = path.resolve()
        if project_graph_path(real):
            return None
        if not real.is_relative_to(project):
            return leave(name,'another project owns the file: it lies outside this project')
        if real in shipped:
            return None
        if not real.is_file():
            return leave(name,'the file is absent')
        found = real.stat()
        first = seen.setdefault((found.st_dev,found.st_ino),name)
        if first != name:
            return leave(name,f'the name {first} gives the same file') if name in aliases else None
        if reason := without_ontology(real):
            return leave(name,reason)
        folder = real.parent
        staged, settings = folder/'sources-staged.jsonl', folder/'kb.json'
        try:
            described = read_json(settings,'kb.json') if settings.is_file() else {}
        except ValueError as error:
            return leave(name,str(error))
        described = described if isinstance(described,dict) else {}
        kbs.append(dict(name=name,kb=locator(project,folder),db=locator(project,real),build_out=f'_local/build-{name}',
                        loop_dir=f'_local/improvement-loop/{name}',staging=locator(project,staged) if staged.is_file() else None,
                        files_dir=f'_local/sources/{name}'))
        targets.append(dict(name=name,kb=name,domain_id=described.get('domain'),label=described.get('domain_label') or name))

    chosen = routes(read_storage(project),aliases,project=project)
    for name,route in chosen.items():
        if name in canonical:
            continue
        if route.fault:
            leave(name,str(route.fault))
        elif not route.local:
            leave(name,f'the server of the profile {route.profile} holds the collection')
        else:
            add(name,Path(os.path.abspath(route.file)) if route.file else aliases[name])
    inside = []
    for place in data.get('inputs',[]):
        if (project/place).resolve().is_relative_to(project):
            inside.append(place)
        else:
            leave(place,'another project owns the source: it lies outside this project')
    download = data.get('download_root')
    if download and not (project/download).resolve().is_relative_to(project):
        leave(download,'the project only downloaded the files, and they lie outside it')
        download = None
    known = {path.resolve() for path in aliases.values()}
    downloaded = (project/download).resolve() if download else None
    local = {key: value for key,value in data.items() if key != 'download_root'}
    for path,group,error in discovery(project,{**local,'inputs':inside,**({'download_root':download} if download else {})}):
        if path.resolve() in known:     # the alias of the catalogue names this file
            continue
        name = source_name(project,path)
        if group == 'downloaded' or downloaded and path.is_relative_to(downloaded):
            leave(name,'the project only downloaded the file')
        elif error:
            leave(name,error)
        else:
            add(name,path)
    unique = {(row['name'],row['reason']): row for row in left_out}
    return dict(kbs=kbs,targets=targets,left_out=list(unique.values()))


def authorized_private(project, path):
    if project is None or not path.is_relative_to(project) or path.is_symlink() or path.resolve() != path:
        return False
    if project_graph_path(path):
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
