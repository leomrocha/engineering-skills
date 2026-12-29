"""Resolve and pin the language brief for an Engineering Writing document."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from checks import check_warning, record_stop
from collection_store import Storage, StoreFault
from mcp_catalog import launch_paths, open_catalog, records

ROOT = Path(__file__).resolve().parents[1]
LANGUAGE_SKILL = 'skills/engineering-controlled-language/SKILL.md'
WRITING_SKILL = 'skills/engineering-writing/SKILL.md'
PROFILES = {'common': None, 'engineering-english': 'en'}
CORE_CHECKS = (
    'consistent technical terms', 'clear references', 'preserved meaning and force',
    'preserved quantities, units, negation, citations and executable text',
)
REVIEW = {
    'discussion': ('coherence during composition',),
    'draft': ('bounded language and coherence review',),
    'final': ('wording and meaning review', 'recheck affected text and combined document coherence'),
    'standard': ('account for each applicable rule with source, evidence and outcome',),
}
OPERATIONS = {
    'lookup': 'kb/resources.py mcp (controlled-language)',
    'check': 'skills/engineering-controlled-language/check.py',
    'audit': 'skills/engineering-controlled-language/audit.py',
    'private_edition': 'kb/controlled_language.py',
}


def read_default(path, fallback, choices):
    if path.is_symlink():
        raise ValueError('writing default must be a direct file')
    if not path.exists():
        return fallback
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict) or value.keys() != {'profile'} or value['profile'] not in choices:
        raise ValueError('invalid writing default')
    return value['profile']


def write_default(path, profile):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.parent.resolve() != path.parent.absolute() or path.is_symlink():
        raise ValueError('writing default must use a direct directory and file')
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump({'profile': profile}, file)
            file.write('\n')
            file.flush()
            os.fsync(file.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def default_locations(project):
    binding = os.environ.get('ENGINEERING_SKILLS_BINDING')
    project = (Path(binding).resolve().parent.parent if binding else project.resolve())
    global_root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return {
        'project': project / '.engineering-skills' / 'writing.json',
        'global': global_root / 'engineering-skills' / 'writing.json',
    }


def defaults(locations):
    return dict(project=read_default(locations['project'], 'global', {*PROFILES, 'global'}),
                **{'global': read_default(locations['global'], 'common', PROFILES)})


def lookup_evidence(term, project=None):
    cfg, root = launch_paths(None, None)
    with ExitStack() as stack:
        if Storage(project):
            catalog, databases = open_catalog(cfg, stack, root, project=project, selected={'controlled-language'})
        else:
            catalog, databases = open_catalog(cfg, stack, root, selected={'controlled-language'})
        if 'controlled-language' not in databases:
            info = catalog.get('controlled-language', {})
            if info.get('_remote'):
                raise StoreFault('server', info.get('error') or 'The copy postgresql of controlled-language does not support this lookup.')
            raise ValueError(catalog.get('controlled-language', {}).get('error', 'controlled-language KB unavailable'))
        db = databases['controlled-language']
        editions = [dict(row) for row in db.execute(
            'SELECT edition_id, revision, url FROM document_edition ORDER BY edition_id'
        )]
        evidence_hash = hashlib.sha256()
        for table, key in (('document_edition', 'edition_id'), ('src_source_passage', 'passage_id'),
                           ('source_statement', 'statement_id'), ('kb_meaning', 'meaning_id')):
            evidence_hash.update(table.encode('ascii'))
            for row in db.execute(f'SELECT * FROM {table} ORDER BY {key}'):
                evidence_hash.update(digest(dict(row)).encode('ascii'))
        hits = records(db, 'passages', {'term': term}, alias='controlled-language') if term else []
    return dict(outcome='checked', editions=editions, passages=hits, version=evidence_hash.hexdigest())


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def lookup_diagnostic(error):
    """Expose recovery guidance without returning paths, SQL or exception details."""
    message = str(error)
    if isinstance(error, StoreFault):       # its text names no host, user or path
        return 'lookup_failed', message
    if message == 'project has no designated canonical data root':
        return 'missing_data_root', 'Set data_root in .engineering-skills/data.json to the canonical data checkout.'
    if message == 'designated data root lacks a Git checkout marker':
        return 'invalid_data_root', 'Check that data_root in .engineering-skills/data.json names a Git checkout.'
    if isinstance(error, FileNotFoundError) or message == 'missing file or not a regular file':
        return 'missing_file', 'Check the catalog and controlled-language file paths in the designated checkout.'
    if isinstance(error, OSError) or message.startswith((
        'cannot access', 'unable to open', 'private database requires', 'authorization denied',
        'attempt to write', 'disk I/O error', 'database is locked',
    )):
        return 'access_failure', 'Check read access to the project configuration and controlled-language catalog.'
    if 'schema' in message or message.startswith((
        'no such table:', 'no such column:', 'file is not a database', 'database disk image is malformed',
        'SQLite integrity check failed', 'broken source or KB reference',
    )):
        return 'schema_error', 'Check the controlled-language database schema and integrity against the runtime.'
    if isinstance(error, (ValueError, KeyError)):
        return 'invalid_configuration', 'Check .engineering-skills/data.json and the project catalog configuration.'
    return 'lookup_failed', 'Check the controlled-language catalog and runtime compatibility.'


def brief(args, locations):
    configured = defaults(locations)
    requested = args.profile or configured['project']
    if requested == 'global' and args.profile is None:
        requested = configured['global']
    language = args.language.lower()
    scope = dict(project=str(locations['project'].parent.parent), document=args.document, task=args.task,
                 language=language, mode=args.mode)
    prior = json.loads(args.pin.read_text(encoding='utf-8'))['brief'] if args.pin else None
    if prior is not None:
        if prior['scope'] != scope:
            raise ValueError('writing context changed; start a new brief')
        if args.profile is not None and prior['requested_profile'] != args.profile:
            raise ValueError('requested profile changed; start a new brief')
        requested = prior['requested_profile']
    profile = requested if requested in PROFILES and PROFILES[requested] in (None, language.split('-')[0]) else 'common'
    unavailable = []
    if (args.profile is not None or prior is not None) and requested != profile:
        unavailable.append(dict(operation='profile', requested=requested, outcome='unable_to_run'))
    if args.mode == 'standard':
        unavailable.append(dict(operation='formal-check', outcome='unable_to_run',
                                reason='use the edition-specific audit with applicability and review receipts'))
    try:
        lookup = lookup_evidence(args.term, locations['project'].parent.parent)
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        code, reason = lookup_diagnostic(exc)
        failure = dict(outcome='unable_to_run', code=code, reason=reason)
        lookup = dict(editions=[], passages=[], **failure)
        unavailable.append(dict(operation='lookup', **failure))
    skills = [LANGUAGE_SKILL, WRITING_SKILL]
    revision = digest(dict(profile=profile, evidence=lookup.get('version'),
                           skills={path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in skills}))
    pinned = dict(scope=scope, profile=profile, profile_version=revision, requested_profile=requested,
                  core_checks=CORE_CHECKS, review_steps=REVIEW[args.mode], skills=skills)
    if prior is not None and digest(prior) != digest(pinned):
        # TODO: the code after this check must handle the missing value
        check_warning(False, 'pinned writing profile or source inventory changed')
    return dict(brief=pinned, operations=OPERATIONS, lookup=lookup, unable_to_run=unavailable)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('defaults')
    setter = commands.add_parser('set-default')
    setter.add_argument('scope', choices=('global', 'project'))
    setter.add_argument('profile', choices=(*PROFILES, 'global'))
    writer = commands.add_parser('brief')
    writer.add_argument('--document', required=True)
    writer.add_argument('--task', required=True)
    writer.add_argument('--language', required=True)
    writer.add_argument('--mode', choices=REVIEW, required=True)
    writer.add_argument('--profile')
    writer.add_argument('--term')
    writer.add_argument('--pin', type=Path)
    args = parser.parse_args()
    try:
        locations = default_locations(args.project)
        if args.action == 'set-default':
            if args.scope == args.profile == 'global':
                raise ValueError('global default requires a named profile')
            write_default(locations[args.scope], args.profile)
        result = brief(args, locations) if args.action == 'brief' else defaults(locations)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        record_stop(exc)
        parser.exit(2, f'writing profile: {exc}\n')


if __name__ == '__main__':
    main()
