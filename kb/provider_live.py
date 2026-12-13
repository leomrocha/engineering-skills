"""Run explicitly authorized public queries under a shared outbound call policy."""
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import fcntl
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from external_sources import dbpedia_page, wikipedia_page

ENDPOINT = {'dbpedia': 'https://dbpedia.org/sparql',
            'wikipedia': 'https://en.wikipedia.org/w/api.php'}
TEMPORARY = {429, 500, 502, 503, 504}
MINIMUM_INTERVAL_SECONDS = 10
MAXIMUM_ATTEMPTS_PER_PAGE = 2
MINIMUM_RETRY_BACKOFF_SECONDS = 5
POLICY_DEFAULTS = {
    'calls': 1,
    'window_seconds': MINIMUM_INTERVAL_SECONDS,
    'attempts_per_page': MAXIMUM_ATTEMPTS_PER_PAGE,
    'backoff_seconds': MINIMUM_RETRY_BACKOFF_SECONDS,
    'timeout_seconds': 20,
}
POLICY_FIELDS = POLICY_DEFAULTS.keys() | {'user_agent'}


def dbpedia_resource(args):
    if 'dbpedia_resource' not in args:
        return None
    resource = args['dbpedia_resource']
    if args.get('access') != 'live' or 'dbpedia' not in args.get('sources', ()):
        raise ValueError('dbpedia_resource requires explicit live DBpedia access')
    if not re.fullmatch(r'[A-Za-z0-9_().,-]{1,160}', resource):
        raise ValueError('dbpedia_resource must be a public DBpedia resource name')
    return resource


def authorize(args):
    """Require a separately supplied public phrase and explicit provider names."""
    dbpedia_resource(args)
    mode = args.get('access', 'local')
    if mode not in {'local', 'external', 'live'}:
        raise ValueError('unknown provider access mode')
    if mode == 'local':
        if 'public_query' in args:
            raise ValueError('public_query requires explicit provider access')
        return mode, None
    if not args.get('sources') or not set(args['sources']) & ENDPOINT.keys():
        raise ValueError('external access requires a named supported provider')
    phrase = args.get('public_query', '')
    if not phrase.strip() or len(phrase) > 192 or re.search(
            r'\b(?:password|secret|private|token|credential|authorization)\b', phrase, re.I
    ) or any(
        not (char.isalnum() or char in ' .,_-()') for char in phrase
    ):
        raise ValueError('public_query must contain only public search words')
    return mode, phrase.strip()


def read_policy():
    config = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    path = config / 'engineering-skills' / 'provider-policy.json'
    if path.is_symlink() or not path.is_file() or path.resolve() != path.absolute():
        raise ValueError('shared outbound call policy is unavailable')
    policy = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(policy, dict) or policy.keys() - POLICY_FIELDS:
        raise ValueError('shared outbound call policy has invalid fields')
    policy = POLICY_DEFAULTS | policy
    for key in POLICY_DEFAULTS:
        value = policy[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError('outbound limits and waits must be finite and positive')
    for key in ('calls', 'attempts_per_page'):
        if type(policy[key]) is not int:
            raise ValueError('outbound call and retry counts must be integers')
    agent = policy.get('user_agent')
    if not isinstance(agent, str) or not re.fullmatch(
            r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+ \((?:https://[A-Za-z0-9./_-]+|[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+)\)',
            agent):
        raise ValueError('outbound policy requires a product version and public contact')
    return policy, path.parent


def retry_after(value, now):
    if not value:
        return 0
    if value.isascii() and value.isdecimal():
        return int(value)
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0, when.timestamp() - now)
    except (TypeError, ValueError, OverflowError):
        return 0


def delay_needed(events, now, calls, seconds, scope=None):
    relevant = [stamp for stamp, name in events if (scope is None or name == scope) and stamp + seconds > now]
    return max(0, relevant[-calls] + seconds - now) if len(relevant) >= calls else 0


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_for(provider, phrase, cursor, agent, resource=None):
    if provider == 'wikipedia':
        fields = dict(action='query', list='search', srsearch=phrase, srlimit='max', format='json',
                      formatversion='2', maxlag='5')
        if cursor is not None:
            if cursor.keys() - {'continue', 'sroffset'}:
                raise ValueError('unexpected Wikipedia continuation fields')
            fields.update(cursor)
    else:
        literal = json.dumps(phrase, ensure_ascii=False)
        binding = f'VALUES ?entity {{ <http://dbpedia.org/resource/{resource}> }} ' if resource else ''
        query = ('SELECT DISTINCT ?entity ?label WHERE { ' + binding +
                 '?entity <http://www.w3.org/2000/01/rdf-schema#label> ?label . '
                 f'FILTER(CONTAINS(LCASE(STR(?label)),LCASE({literal}))) ' + '}')
        fields = dict(query=query, format='application/sparql-results+json')
    return Request(ENDPOINT[provider] + '?' + urlencode(fields), headers={'User-Agent': agent,
                       'Accept': 'application/json' if provider == 'wikipedia' else 'application/sparql-results+json'})


def dbpedia_anytime_error(status, headers):
    return status == 500 and any(
        name.casefold() == 'x-sql-state' and value.strip() == 'S1TAT'
        for name, value in headers.items()
    )


def read_json_response(response):
    try:
        return json.load(response)
    except (ValueError, UnicodeError):
        return None


def transport(request, timeout):
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            return response.status, dict(response.headers), read_json_response(response)
    except HTTPError as error:
        with error:
            headers = dict(error.headers)
            payload = None
            if request.full_url.partition('?')[0] == ENDPOINT['dbpedia'] and dbpedia_anytime_error(error.code, headers):
                try:
                    payload = read_json_response(error)
                except (OSError, HTTPException):
                    pass  # Keep the HTTP status and retry policy for a failed body read.
            return error.code, headers, payload
    except (URLError, TimeoutError):
        return None, {}, None


class SharedQuota:
    """One account-level policy and attempt history for all local MCP processes."""
    def __init__(self, policy, directory, *, now=time.time, sleep=time.sleep):
        self.policy = policy
        self.directory = directory
        self.now = now
        self.sleep = sleep

    @contextmanager
    def state(self):
        if self.directory.is_symlink() or self.directory.resolve() != self.directory.absolute():
            raise ValueError('use a direct policy directory')
        statefile = self.directory / 'provider-attempts.json'
        fd = os.open(self.directory / 'provider-attempts.lock', os.O_CREAT | os.O_RDWR |
                     os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(fd, 'w') as lock:
            meta = os.fstat(lock.fileno())
            if meta.st_uid != os.getuid() or not stat.S_ISREG(meta.st_mode) or meta.st_mode & 0o077:
                raise ValueError('outbound lock access is unsafe')
            fcntl.flock(lock, fcntl.LOCK_EX)
            if statefile.is_symlink() or (statefile.exists() and not statefile.is_file()):
                raise ValueError('outbound attempt state must be a direct file')
            state = json.loads(statefile.read_text()) if statefile.exists() else dict(events=[], next={})

            def save():
                with NamedTemporaryFile(mode='w', dir=self.directory, delete=False) as data:
                    pending = Path(data.name)
                    try:
                        json.dump(state, data)
                        data.flush()
                        os.fsync(data.fileno())
                        pending.replace(statefile)
                    finally:
                        pending.unlink(missing_ok=True)

            yield state, save

    def attempt(self, provider, request, send):
        settings = self.policy
        with self.state() as (state, save):
            now = self.now()
            events = state['events']
            wait = max(0, state['next'].get(provider, 0) - now,
                       delay_needed(events, now, 1, MINIMUM_INTERVAL_SECONDS),
                       delay_needed(events, now, settings['calls'], settings['window_seconds']))
            if provider == 'wikipedia':
                # Apply both policies, including the one-request-at-a-time lock above.
                wait = max(wait, delay_needed(events, now, 200, 60, provider),
                           delay_needed(events, now, 1, 0.201, provider))
            if wait > settings['timeout_seconds']:
                return None
            if wait:
                self.sleep(wait)
            started = self.now()
            if started < now + wait:
                return None
            events.append((started, provider))
            horizon = max(60, settings['window_seconds'])
            state['events'] = [event for event in events if event[0] + horizon > started]
            save()
            status, headers, payload = send(request, settings['timeout_seconds'])
            finished = self.now()
            headers = {key.casefold(): value for key, value in headers.items()}
            api_error = (payload.get('error') or {}).get('code') if isinstance(payload, dict) else None
            delay = retry_after(headers.get('retry-after'), finished)
            if provider == 'wikipedia' and finished - started > 1:
                delay = max(delay, 5)
            if status in TEMPORARY or status is None or api_error == 'maxlag':
                delay = max(delay, MINIMUM_RETRY_BACKOFF_SECONDS, settings['backoff_seconds'])
            state['next'][provider] = finished + delay
            save()
            return status, headers, payload, api_error


def query(provider, phrase, quota, send=transport, *, resource=None):
    settings = quota.policy
    rows, seen, cursor, trace = [], set(), None, []
    state = dict(kb=provider, access='live', queried=False, attempted=True, match_count=0, outcome='incomplete',
                 used_endpoint=ENDPOINT[provider], limits=dict(calls=settings['calls'],
                 window_seconds=settings['window_seconds'], minimum_interval_seconds=MINIMUM_INTERVAL_SECONDS,
                 scope='local account'), attempts=trace)

    if provider == 'dbpedia' and resource is not None:
        state['resource'] = 'http://dbpedia.org/resource/' + resource

    def result(outcome, reason=None):
        state.update(outcome=outcome, match_count=len(rows), outbound_attempts=len(trace))
        if reason:
            state['reason'] = reason
        return state, rows

    try:
        while True:
            request = request_for(provider, phrase, cursor, settings['user_agent'], resource)
            for _ in range(min(settings['attempts_per_page'], MAXIMUM_ATTEMPTS_PER_PAGE)):
                attempt = quota.attempt(provider, request, send)
                if attempt is None:
                    return result('incomplete', 'outbound wait exceeds the configured timeout')
                status, headers, body, api_error = attempt
                state['queried'] = True
                trace.append(dict(status=status, api_error=api_error, continuation=cursor is not None))
                state['retrieved_at'] = datetime.fromtimestamp(quota.now(), timezone.utc).isoformat()
                if provider == 'dbpedia' and dbpedia_anytime_error(status, headers):
                    try:
                        page, _ = dbpedia_page(body, headers)
                    except (KeyError, TypeError, ValueError):
                        pass  # An unreadable error body keeps the ordinary retry policy.
                    else:
                        rows.extend(page)
                        return result('incomplete', 'DBpedia reported a partial result')
                if status not in TEMPORARY and status is not None and api_error != 'maxlag':
                    break
            else:
                return result('incomplete', 'temporary failure and retry allowance exhausted')
            partial_response = provider == 'dbpedia' and status == 206
            if api_error or (status != 200 and not partial_response):
                return result('incomplete', 'provider returned an unsuccessful response')
            if provider == 'dbpedia':
                if partial_response and not isinstance(body, dict):
                    return result('incomplete', 'DBpedia reported a partial result without a readable body')
                page, outcome = dbpedia_page(body, headers)
                rows.extend(page)
                if partial_response or outcome == 'incomplete':
                    return result('incomplete', 'DBpedia reported a partial result')
                return result('complete_with_results' if rows else 'complete_no_match')
            page, cursor, _ = wikipedia_page(body)
            rows.extend(page)
            if cursor is None:
                return result('complete_with_results' if rows else 'complete_no_match')
            token = json.dumps(cursor, sort_keys=True)
            if token in seen:
                return result('incomplete', 'repeated Wikipedia continuation')
            seen.add(token)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return result('incomplete', 'provider response or shared outbound policy state is invalid')
