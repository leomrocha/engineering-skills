"""Private project log with verified closed segments. POSIX, Python standard library."""
import argparse
import contextlib
import datetime
import fcntl
import gzip
import hashlib
import importlib.util
import json
import io
import subprocess
import zlib
import zipfile
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import sqlite3
import stat
import sys
import unicodedata


def encode(value):
    return (json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False) + '\n').encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def private_warnings(event):
    """The places of the entry that can hold a private value, with field, line and reason. The entry stays complete."""
    path=Path(__file__).resolve().with_name('share.py')
    if not path.is_file():
        return []
    spec=importlib.util.spec_from_file_location('engineering_skills_share',path)
    module=sys.modules.get(spec.name)
    if module is None:
        module=importlib.util.module_from_spec(spec)
        sys.modules[spec.name]=module
        spec.loader.exec_module(module)
    return module.private_warnings(event,Path.cwd())


def check(test, message):
    if not test:
        raise ValueError(message)


def seg(number):
    return f'segment-{number:08d}.jsonl'


# Names that a write creates before the state records them. A process stop between the two leaves the file.
STAGED=re.compile(r'\.pending-[0-9a-f]{24}|disposable-[0-9a-f]{20}\.jsonl')
PAYLOAD=re.compile(r'payload-([0-9a-f]{64})\.json')
RESULT=re.compile(r'compaction-L\d+-\d+\.\d+-\d+\.\d+-([0-9a-f]{64})\.json')


def update_limits(state, args):
    for key in ('budget', 'reserve'):
        value = getattr(args, key)
        if value is not None:
            check(value >= (0 if key == 'reserve' else 1), f'invalid {key}')
            state[key] = value
    if getattr(args, 'compact_after', None) is not None:
        check(args.compact_after >= 0, 'invalid compact-after')
        state['compact_after'] = args.compact_after


@contextlib.contextmanager
def directory(path, create=False, *, shared=False):
    # Walk anchored FDs. Never follow a symlink, including in a parent component.
    path = Path(path)
    check('..' not in path.parts, 'parent traversal')
    path = path.absolute()
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    # A folder above is only a way to the log. This opening needs no permission to list its names.
    through = os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_SEARCH', getattr(os, 'O_PATH', os.O_RDONLY))
    read_from = len(path.parts) - (2 if create else 1)  # fsync of the parent of a new folder needs a readable one.
    fd = os.open('/', through if read_from > 0 else flags)
    try:
        for i, part in enumerate(path.parts[1:], 1):
            if create and i == len(path.parts) - 1:
                os.mkdir(part, mode=0o700, dir_fd=fd)
                os.fsync(fd)
            child = os.open(part, flags if i >= read_from else through, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        check(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
              'log store must be private and owned by this user')
        fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


KEPT='the caller keeps the file'
NO_HOLDERS='no program can show the open files of this computer'


LSOF_ESCAPE=re.compile(rb'\\(?:x([0-9a-f]{2})|(\\))')


def lsof_name(name):
    """The bytes of a path in the output of lsof, which writes a code for a backslash, and in the C locale for an accent."""
    return LSOF_ESCAPE.sub(lambda m:bytes([int(m[1],16)]) if m[1] else m[2],name)


class NoHolders(ValueError):
    """The host has no file lease and no program that names the holders of a file."""


class Store:
    def __init__(self, fd):
        self.fd = fd
        self.state = {}
        self.held = None

    def info(self, name):
        check(Path(name).name == name and name not in ('', '.', '..'), 'invalid store path')
        st = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        check(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
              and not st.st_mode & 0o077, f'unsafe ownership, mode or link: {name}')
        return st

    def read(self, name):
        st = self.info(name)
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self.fd)
        with os.fdopen(fd, 'rb') as stream:
            check(os.path.samestat(st, os.fstat(fd)), f'changed file: {name}')
            return stream.read()

    def usage(self):
        return {name: self.info(name).st_size for name in sorted(os.listdir(self.fd))}

    def free(self):
        st = os.fstatvfs(self.fd)
        return st.f_frsize * st.f_bavail

    def room(self, additional):
        sizes = self.usage()
        used, free = sum(sizes.values()), self.free()
        block=os.fstatvfs(self.fd).f_frsize
        projected=((additional+block-1)//block+2)*block if additional else 0
        if (self.state.get('budget') is not None and used + additional > self.state['budget']) or free - projected < self.state['reserve']:
            raise ValueError(json.dumps(dict(reason='space limit; growth stopped', files=sizes,
                protected=self.protected(), used=used, available=free, temporary_bytes=additional, projected_disk_bytes=projected,
                budget=self.state['budget'], reserve=self.state['reserve'],
                choices=['free space','approve another destination','explicitly lower reserve'])))

    def put(self, name, data, verifier=None):
        # Copy-on-write. A failed or interrupted write leaves the prior file intact.
        self.room(len(data))
        temp = '.pending-' + secrets.token_hex(12)
        fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=self.fd)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            staged = self.read(temp)
            check(staged == data, 'staged write mismatch')
            if verifier:
                verifier(staged)
            self.room(0)
            os.replace(temp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)
            os.fsync(self.fd)
        finally:
            if temp in os.listdir(self.fd):
                os.unlink(temp, dir_fd=self.fd)

    def save(self):
        self.put('state.json', encode(self.state))

    def protected(self):
        return dict(active=seg(self.state['active']), investigations=self.state['holds'],
                    archives=sorted(n+'.gz' for n in self.state['archives']),
                    payloads=sorted(self.state['objects']), batches=self.state['jobs'],
                    interrupted=self.state.get('interrupted',{}), metadata=['state.json', 'index.json'])

    def open_files(self):
        """The names of the files of this store that another process holds, from one call of lsof."""
        if self.held is None:
            program=shutil.which('lsof')
            if not hasattr(fcntl,'F_GETPATH'):
                raise NoHolders(NO_HOLDERS)
            folder=fcntl.fcntl(self.fd,fcntl.F_GETPATH,b'\0'*1024).rstrip(b'\0')+b'/'
            lines=subprocess.run([program,'-n','-P','-F','pn'],capture_output=True,stdin=subprocess.DEVNULL).stdout.splitlines() if program else []
            if not any(line[:1]==b'p' for line in lines):
                raise NoHolders(NO_HOLDERS)
            self.held=set()
            own=False
            for line in lines:
                if line[:1]==b'p':
                    own=line[1:]==str(os.getpid()).encode()
                elif line[:1]==b'n' and not own and (name:=lsof_name(line[1:])).startswith(folder):
                    self.held.add(os.fsdecode(name[len(folder):]))
        return self.held

    def blocked_use(self, name):
        """The reason why the cleanup cannot take the file now, or None."""
        try:
            with self.locked(name,optional=True) as lock:
                return 'in use' if lock is None else None
        except (NoHolders,PermissionError) as error:
            return str(error)

    @contextlib.contextmanager
    def locked(self, name, optional=False):
        st = self.info(name)
        fd = os.open(name, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        try:
            check(os.path.samestat(st, os.fstat(fd)), 'changed target: '+name)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if sys.platform.startswith('linux'):
                    fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_WRLCK)
                elif name in self.open_files():
                    raise BlockingIOError('in use: '+name)
            except BlockingIOError:
                if not optional:
                    raise
                yield None
                return
            yield fd
        finally:
            os.close(fd)


    def leftovers(self, names):
        """Files of a stopped write. The store keeps them and no record refers to them."""
        st = self.state
        intent = st.get('intent') or {}
        recorded = {*st['objects'], *st['copies'], intent.get('object')}
        found = []
        for name in sorted(set(names) - recorded):
            payload = PAYLOAD.fullmatch(name)
            result = RESULT.fullmatch(name)
            if (STAGED.fullmatch(name) or payload and payload[1] == digest(self.read(name))
                    or result and result[1] == digest(self.read(name))):
                found.append(name)
        return found

    def inspect(self):
        sizes = self.usage()
        st = self.state
        known = {'state.json','index.json'}
        known.update(seg(i) for i in range(1, st['active']+1))
        for n in st['archives']:
            known.add(n+'.gz')
        known.update(st['copies'])
        known.update(st['objects'])
        known.update(st['indexes'])
        known.update((COMPACT_LEASE,*(r['name'] for r in st.get('results',[]))))
        for job in st['jobs']:
            known.update(('work-'+job+'.lock','handoff-'+job+'.json'))
        if st.get('intent'):
            intent = st['intent']
            known.add(seg(intent['number']))
            if intent['kind']=='adopt_segment':
                known.add(seg(intent['number']+1))
            if intent.get('object'):
                known.add(intent['object'])
        unknown = sizes.keys()-known
        unknown -= set(self.leftovers(unknown))
        check(not unknown,'unowned entries: '+str(sorted(unknown)))
        return sizes

    def blob(self, row):
        if 'payload' not in row:
            return row
        name=row['payload']
        check(name in self.state['objects'], 'unregistered payload')
        data=self.read(name)
        check(name=='payload-'+digest(data)+'.json','payload digest mismatch')
        return json.loads(data)

    def new_segment(self):
        old=self.state['active']
        if not self.state['cursors'][seg(old)]['count']:
            return old
        self.preindex(old)
        n=old+1
        self.state['intent']=dict(kind='close',number=n)
        self.room(len(encode(self.state))*3)
        self.save()
        self.finish_close()
        return n

    def finish_close(self):
        n=self.state['intent']['number']
        name=seg(n)
        if name not in os.listdir(self.fd):
            self.put(name,b'')
        check(self.info(name).st_size==0,'unexpected next segment')
        self.state['active']=n
        self.state['cursors'][name]=cursor(self.info(name))
        del self.state['intent']
        self.save()

    def append(self, event, reader, collected=None):
        """Save one entry, and name each wrong field in `fields` (storable).

        `collected` is the position of a capture file, and one write stores it with the cursor.
        """
        event,wrong=storable(event)
        warnings=private_warnings(event)
        warning=dict(**(dict(warnings=warnings) if warnings else {}),**(dict(fields=wrong) if wrong else {}))
        key=event.get('event_id')
        previous=self.state.get('last_event',{})
        if key and key==previous.get('id'):
            check(previous['sha256']==digest(encode(event)),'retry event differs')
            return dict(previous['receipt'],**warning)
        row=dict(event, date=now())
        n=self.state['active']
        c=self.state['cursors'][seg(n)]
        data=encode(row)
        object_name=None
        original=None
        tokens=reader(data)
        limit=allowance(self.state['reader'])
        if tokens>limit:
            original=data
            object_name='payload-'+digest(original)+'.json'
            data=encode(dict(payload=object_name))
            tokens=reader(data)
            check(tokens<=limit,'even the payload reference exceeds the reader allowance')
        if c['tokens']+tokens>limit:
            n=self.new_segment()
            c=self.state['cursors'][seg(n)]
        name=seg(n)
        verify_stat(c,self.info(name))
        ordinal=c['count']+1
        intent=dict(kind='append',number=n,ordinal=ordinal,frame=data.decode(),tokens=tokens,
                    object=object_name,date=row['date'],event_id=key,event_hash=digest(encode(event)))
        if collected is not None:
            intent['collected']=collected
        self.state['intent']=intent
        # Payloads are durable before the intent can refer to them. A payload of a stopped
        # append stays in the store, and status lists it under leftovers.
        self.room(len(data)+(len(original) if original else 0)+len(encode(self.state))*3+4096)
        if original is not None:
            self.put(object_name,original)
            self.state['objects'][object_name]=len(original)
        self.save()
        self.finish_append(False)
        return dict(ref=f'{n}:{ordinal}',active=name,tokens=tokens,payload=object_name,**warning)

    def finish_append(self, recovering):
        intent=self.state['intent']
        n=intent['number']
        name=seg(n)
        data=intent['frame'].encode()
        c=self.state['cursors'][name]
        st=self.info(name)
        check(st.st_ino==c['inode'] and c['bytes']<=st.st_size<=c['bytes']+len(data),
              'segment size or identity differs from append intent; bytes preserved')
        fd=os.open(name,os.O_RDWR|os.O_APPEND|os.O_NOFOLLOW,dir_fd=self.fd)
        try:
            check(os.path.samestat(st,os.fstat(fd)),'segment replaced')
            if recovering:
                # A full prefix audit is limited to crash recovery, never normal append.
                with os.fdopen(os.dup(fd),'rb') as stream:
                    chain=EMPTY
                    offset=0
                    for _ in range(c['count']):
                        line=stream.readline()
                        check(line.endswith(b'\n'),'earlier segment corruption; kept original')
                        offset+=len(line)
                        chain=extend(chain,line)
                    check(offset==c['bytes'] and chain==c['chain'],
                          'earlier segment corruption; kept original')
                if intent.get('object'):
                    self.blob({'payload':intent['object']})
            trailing=st.st_size-c['bytes']
            check(os.pread(fd,trailing,c['bytes'])==data[:trailing],
                  'interrupted tail conflicts with intent; preserved for investigation')
            if recovering and 0<trailing<len(data):
                # Freeze the incomplete bytes in place. Their ordinal was never committed.
                self.state.setdefault('interrupted',{})[name]=dict(offset=c['bytes'],
                    tail_bytes=trailing,tail_sha256=digest(data[:trailing]),status='incomplete tail preserved')
                self.state['holds'].setdefault(str(n),[]).append('interrupted append')
                self.state['intent']=dict(kind='close',number=n+1)
                self.save()
                self.finish_close()
                return
            self.room(len(data)-trailing+len(encode(self.state))+512)
            view=memoryview(data)[trailing:]
            while view:
                written=os.write(fd,view)
                check(written>0,'zero-byte append')
                view=view[written:]
            os.fsync(fd)
            st=os.fstat(fd)
        finally:
            os.close(fd)
        c.update(bytes=st.st_size,ino_time=st.st_ctime_ns,count=intent['ordinal'],
                 tokens=c['tokens']+intent['tokens'],chain=extend(c['chain'],data),
                 first=c['first'] or intent['date'],last=intent['date'])
        self.state['last_event']=dict(id=intent.get('event_id'),sha256=intent.get('event_hash'),
            receipt=dict(ref=f"{n}:{intent['ordinal']}",active=name,tokens=intent['tokens'],payload=intent['object']))
        if 'collected' in intent:
            self.state['collected']=intent['collected']
        del self.state['intent']
        self.save()

    def recover(self):
        intent=self.state.get('intent')
        if intent:
            if intent['kind']=='close':
                self.finish_close()
            elif intent['kind']=='append':
                self.finish_append(True)
            elif intent['kind']=='adopt_segment':
                return self.finish_adoption()
            else:
                raise ValueError('unsupported recovery intent')

    def adoption_cursor(self,raw,st):
        """Validate original JSON Lines and calculate metadata without changing the bytes."""
        check(raw and raw.endswith(b'\n'),'empty or incomplete plain segment')
        counter=tokenizer(self.state['reader'])
        record=cursor(st)
        record['bytes']=len(raw)
        for line in raw.splitlines(keepends=True):
            check(line.endswith(b'\n'),'incomplete plain record')
            row=self.blob(json.loads(line.decode('utf-8')))
            validate_event(row,dated=True)
            record['count']+=1
            record['tokens']+=counter(line)
            record['chain']=extend(record['chain'],line)
            record['first']=record['first'] or row['date']
            record['last']=row['date']
        return record

    def finish_adoption(self):
        intent=self.state['intent']
        n=intent['number']
        source,target=intent['source'],intent['target']
        check(n==self.state['active']+1 and target==seg(n),'unexpected adoption target')
        check(n not in self.state['order'] and target not in self.state['cursors'],'adoption target already registered')
        files=os.listdir(self.fd)
        check((source in files)!=(target in files),'ambiguous adoption paths; files preserved')
        name=source if source in files else target
        with self.locked(name) as fd:
            st=os.fstat(fd)
            with os.fdopen(os.dup(fd),'rb') as stream:
                raw=stream.read()
            check(digest(raw)==intent['sha256'],'adoption bytes changed; file preserved')
            record=self.adoption_cursor(raw,st)
            if name==source:
                check(target not in os.listdir(self.fd),'adoption target already exists')
                os.fsync(fd)
                os.rename(source,target,src_dir_fd=self.fd,dst_dir_fd=self.fd)
            os.fsync(self.fd)
            record['ino_time']=os.fstat(fd).st_ctime_ns
        next_name=seg(n+1)
        if next_name not in os.listdir(self.fd):
            self.put(next_name,b'')
        next_stat=self.info(next_name)
        check(next_stat.st_size==0,'unexpected next segment; preserved')
        self.state['cursors'].update({target:record,next_name:cursor(next_stat)})
        self.state['active']=n+1
        del self.state['intent']
        self.save()
        return dict(source=source,target=target,sha256=intent['sha256'],records=record['count'])

    def adopt_segments(self):
        """Register valid lineage collisions before taking the compaction read view."""
        adopted=[]
        blocked=[]
        for n in range(1,self.state['active']):
            name=seg(n)
            seal=self.state['archives'].get(name)
            if not seal or self.state.get('pending_archive',{}).get('name')==name:
                continue
            try:
                raw=self.read(name)
            except FileNotFoundError:
                continue
            except (OSError,ValueError) as error:
                blocked.append(dict(source=name,reason=str(error)))
                continue
            sha256=digest(raw)
            if sha256==seal['sha256']:
                continue
            try:
                check(str(n) not in self.state['holds'] and name not in self.state.get('interrupted',{}),
                      'open investigation or interrupted original')
                selected=[]
                self.committed(n,selected=selected)
                check(selected==[name+'.gz'],'registered archive failed verification')
                index='index-'+name+'.json'
                check(index in self.state['indexes'] and self.archived_rows(n)==records_for(self,n),
                      'registered archive index failed verification')
                with self.locked(name) as fd:
                    st=os.fstat(fd)
                    with os.fdopen(os.dup(fd),'rb') as stream:
                        check(hashlib.file_digest(stream,'sha256').hexdigest()==sha256,
                              'plain segment changed during verification')
                    self.adoption_cursor(raw,st)
                    active=self.state['active']
                    self.preindex(active)
                    target=seg(active+1)
                    check(not {target,seg(active+2)}.intersection(os.listdir(self.fd)),
                          'adoption or next active path already exists')
                    self.state['intent']=dict(kind='adopt_segment',number=active+1,
                                              source=name,target=target,sha256=sha256)
                    self.room(len(encode(self.state))*3)
                    self.save()
                adopted.append(self.finish_adoption())
            except (OSError,ValueError,KeyError,TypeError) as error:
                blocked.append(dict(source=name,reason=str(error)))
                self.state=load(self.fd).state
                if self.state.get('intent'):
                    break
        return adopted,blocked

    def preindex(self,n):
        name=seg(n)
        c=self.state['cursors'][name]
        raw=self.read(name)
        interruption=self.state.get('interrupted',{}).get(name)
        if interruption:
            check(digest(raw[c['bytes']:])==interruption['tail_sha256'],'interrupted tail changed')
            raw=raw[:c['bytes']]
        lines=raw.splitlines(keepends=True)
        check(len(lines)==c['count'] and len(raw)==c['bytes'],'original count or size mismatch')
        chain=EMPTY
        records=[]
        for j,line in enumerate(lines,1):
            chain=extend(chain,line)
            row=self.blob(json.loads(line))
            validate_event(row,dated=True)
            records.append(summary(row,f'{n}:{j}'))
        counter=tokenizer(self.state['reader'])
        check(sum(counter(line) for line in lines)==c['tokens'],'reader count mismatch at segment boundary')
        check(chain==c['chain'],'original chain mismatch; retained')
        return raw,records

    def compress(self,n):
        state=self.state
        name=seg(n)
        check(name not in state.get('interrupted',{}),'interrupted original retained for investigation')
        check(1<=n<state['active'],'only a closed segment can be compressed')
        if name in state['archives']:
            seal=state['archives'][name]
            check(digest(self.read(name+'.gz'))==seal['compressed_sha256'],'archive changed')
            return seal
        raw,records=self.preindex(n)
        idx='index-'+name+'.json'
        c=state['cursors'][name]
        packed=gzip.compress(raw,mtime=0)
        check(len(packed)>=18 and packed[:3]==b'\x1f\x8b\x08' and
              int.from_bytes(packed[-8:-4],'little')==zlib.crc32(raw) and
              int.from_bytes(packed[-4:],'little')==len(raw)%2**32,
              'gzip framing, CRC or declared original size mismatch')
        seal=dict(segment=n, format='gzip(UTF-8 JSON Lines)', records=c['count'],
                  first=c['first'],last=c['last'],archived=now(),bytes=len(raw),
                  compressed_bytes=len(packed),sha256=digest(raw),compressed_sha256=digest(packed))
        index=encode(records)
        state['indexes'][idx]=digest(index)
        state['archives'][name]=seal
        state['order'].append(n)
        if len(state['order'])%10==0:
            key=str(len(state['order'])//10)
            state['jobs'][key]=dict(segments=state['order'][-10:],state='pending',attempts=0,
                                    improvement=None)
            state['batch_boundary']=key
        # Persist pending ownership before publishing either immutable file.
        state['pending_archive']=dict(name=name,index=idx)
        self.room(len(packed)+len(index)+len(encode(state))*3+4096)
        self.save()
        return self.finish_compress(n,packed,index)

    def finish_compress(self,n,packed=None,index=None):
        state=self.state
        name=seg(n)
        pending=state['pending_archive']
        check(name==pending['name'],'retry compression of '+pending['name'])
        seal=state['archives'][name]
        if packed is None:
            raw,records=self.preindex(n)
            packed=gzip.compress(raw,mtime=0)
            index=encode(records)
        check(digest(packed)==seal['compressed_sha256'] and digest(index)==state['indexes'][pending['index']],
              'compression retry differs')
        for path,data in ((pending['index'],index),(name+'.gz',packed)):
            if path in os.listdir(self.fd):
                check(self.read(path)==data,'changed pending file '+path)
            else:
                self.put(path,data)
        del state['pending_archive']
        self.save()
        return seal

    def finish_boundary(self):
        if self.state.get('batch_boundary'):
            self.new_segment()
            del self.state['batch_boundary']
            self.save()

    def archived_rows(self,n):
        seal=self.state['archives'][seg(n)]
        rows,receipt=salvage(self,n,seal)
        check(receipt['complete'],'archive incomplete: '+str(receipt['errors']))
        return rows

    def segment(self,n):
        check(1<=n<=self.state['active'],'unknown segment')
        name=seg(n)
        if name in self.state['archives']:
            self.archived_rows(n)
            return gzip.decompress(self.read(name+'.gz'))
        return self.read(name)

    def committed(self,n,diagnostics=None,*,selected=None):
        """Read one committed segment, preferring its published archive."""
        name=seg(n)
        cursor=self.state['cursors'][name]
        seal=self.state['archives'].get(name)
        if self.state.get('pending_archive',{}).get('name')==name:
            seal=None
        paths=(name+'.gz',name) if seal else (name,)
        failures=[]
        for path in paths:
            try:
                raw=self.read(path)
                if path.endswith('.gz'):
                    check(seal['segment']==n and (seal['first'],seal['last'])==(cursor['first'],cursor['last']),
                          'archive segment or date range mismatch')
                    check(len(raw)==seal['compressed_bytes'] and digest(raw)==seal['compressed_sha256'],
                          'archive compressed size or digest mismatch')
                    raw=gzip.decompress(raw)
                    check(len(raw)==seal['bytes'] and digest(raw)==seal['sha256']
                          and cursor['count']==seal['records'], 'archive original size, digest or count mismatch')
                else:
                    raw=raw[:cursor['bytes']]
                lines=raw.splitlines(keepends=True)
                chain=EMPTY
                for line in lines:
                    chain=extend(chain,line)
                check(len(raw)==cursor['bytes'] and len(lines)==cursor['count'] and chain==cursor['chain'],
                      'committed size, count or hash chain mismatch')
            except (OSError,ValueError,EOFError,zlib.error,KeyError,TypeError) as error:
                failures.append(dict(path=path,reason=str(error)))
                continue
            if failures and diagnostics is not None:
                diagnostics.append(dict(state='fallback',first=f'{n}:1',last=f"{n}:{cursor['count']}",
                                        entries=cursor['count'],path=path,failures=failures))
            if selected is not None:
                selected.append(path)
            return lines
        if diagnostics is None:
            raise ValueError(f'damaged segment {name}; the pointer stays: {failures}')
        diagnostics.append(dict(state='pending',first=f'{n}:1',last=f"{n}:{cursor['count']}",
                                entries=cursor['count'],failures=failures))
        return None

    def after(self,pointer,limit=None,last=None,*,diagnostics=None,covered=(),through=None):
        """Read committed events. A diagnostics list opts into continuing past gaps."""
        start,skip=position(pointer)
        found=[]
        coverage=iter(covered)
        interval=next(coverage,None)
        for n in range(max(1,start),(last or self.state['active'])+1):
            if limit is not None and len(found)>=limit:
                break
            passed=skip if n==start else 0
            count=self.state['cursors'][seg(n)]['count']
            if through and n==through[0]:
                count=min(count,through[1])
            pending=[]
            for ordinal in range(passed+1,count+1):
                key=(n,ordinal)
                while interval and interval[1]<key:
                    interval=next(coverage,None)
                if not interval or key<interval[0]:
                    pending.append(ordinal)
            if not pending:
                continue
            selected=[]
            lines=self.committed(n,diagnostics,selected=selected)
            if lines is None:
                gap=diagnostics.pop()
                for run in self.contiguous([(f'{n}:{j}',None) for j in pending]):
                    diagnostics.append(dict(gap,first=run[0][0],last=run[-1][0],entries=len(run)))
                continue
            for ordinal in pending:
                ref=f'{n}:{ordinal}'
                path=selected[0]
                try:
                    row=json.loads(lines[ordinal-1])
                    if isinstance(row,dict) and isinstance(payload:=row.get('payload'),str) and payload in self.state['objects']:
                        path=payload
                    row=self.blob(row)
                    validate_event(row,dated=True)
                except (OSError,ValueError,KeyError,TypeError) as error:
                    if diagnostics is None:
                        raise
                    diagnostics.append(dict(state='pending',first=ref,last=ref,entries=1,
                                            failures=[dict(path=path,reason=str(error))]))
                    continue
                found.append((ref,row))
                if limit is not None and len(found)>=limit:
                    return found
        return found

    def contiguous(self,entries):
        """Group entries into adjacent runs in committed log order."""
        run=[]
        previous=None
        for entry in entries:
            segment,ordinal=position(entry[0])
            if previous and (previous!=(segment,ordinal-1) if ordinal>1
                             else run[-1][0]!=self.end(segment-1)):
                yield run
                run=[]
            run.append(entry)
            previous=segment,ordinal
        if run:
            yield run

    def waiting(self,pointer):
        n,ordinal=position(pointer)
        return sum(c['count'] for name,c in self.state['cursors'].items() if int(name[8:16])>n)+(
            self.state['cursors'][seg(n)]['count']-ordinal if n else 0)

    def last(self):
        return self.end(self.state['active'])

    def pointer(self,reader):
        return self.state.get('pointers',{}).get(reader,{}).get('ref')

    def readers(self):
        total=self.waiting(None)
        stored=self.state.get('pointers',{})
        rows={}
        for name in (*READERS,*sorted(stored.keys()-set(READERS))):
            ref=self.pointer(name)
            waiting=self.waiting(ref)
            rows[name]=dict(pointer=ref,read=total-waiting,waiting=waiting,moved=stored.get(name,{}).get('moved'))
        mark=self.state.get('compact_after') or COMPACT_AFTER
        return dict(last=self.last(),entries=total,behind=[n for n,r in rows.items() if r['waiting']>=mark],readers=rows)

    def move(self,reader,ref):
        self.state.setdefault('pointers',{})[reader]=dict(ref=ref,moved=now())

    def result_rows(self,record):
        """The rows of one stored compaction result, after a check of its digest."""
        data=self.read(record['name'])
        check(digest(data)==record['sha256'],'changed compaction result '+record['name'])
        return unpack(json.loads(data)['groups'])

    def live(self):
        return [r for r in self.state.get('results',[]) if not r['joined_into']]

    def sound_rows(self,record):
        """The rows of one stored result and the reason of its damage. The original entries replace an absent or changed file."""
        try:
            return self.result_rows(record),None
        except (OSError,ValueError,KeyError,TypeError) as error:
            reason='absent file' if isinstance(error,FileNotFoundError) else str(error)
        first,last=position(record['first']),position(record['last'])
        try:
            before=f'{first[0]}:{first[1]-1}' if first[1]>1 else self.end(first[0]-1)
            rows=[compact_row(ref,row) for ref,row in self.after(before,last=last[0],through=last)]
            check(len(rows)==record['entries'],'the original entries differ in number from the result')
        except (OSError,ValueError,KeyError,TypeError) as error:
            return None,f'{reason}; {error}'
        return rows,reason

    def end(self,n):
        """The last entry of the segments 1 to n."""
        return next((f"{i}:{self.state['cursors'][seg(i)]['count']}" for i in range(n,0,-1) if self.state['cursors'][seg(i)]['count']),None)

    def neighbours(self,small):
        """The first `JOIN` results that hold one continuous part of the log."""
        run=[]
        for record in sorted(small,key=lambda r:position(r['first'])):
            if run and self.waiting(run[-1]['last'])!=self.waiting(record['first'])+1:
                run=[]
            run.append(record)
            if len(run)==JOIN:
                return run
        return None

    def joined_results(self,sizes,keep=()):
        """Removable and kept files of the results that a later compaction joined."""
        items=[]
        blocked=[]
        records={r['name']:r for r in self.state.get('results',[])}
        for name,record in sorted(records.items()):
            if not record['joined_into'] or name not in sizes:
                continue
            target=record
            while target['joined_into']:
                target=records[target['joined_into']]
            try:
                held,old=({ref for row in self.result_rows(r) for ref in row_refs(row)} for r in (target,record))
            except (OSError,ValueError,KeyError,TypeError) as error:
                blocked.append(dict(path=name,reason='absent live result' if isinstance(error,FileNotFoundError) else str(error)))
                continue
            reason=('entries absent from the live result' if not old<=held else
                    KEPT if name in keep else self.blocked_use(name))
            if reason:
                blocked.append(dict(path=name,reason=reason))
                continue
            st=self.info(name)
            items.append(dict(path=name,bytes=st.st_size,allocated_bytes=st.st_blocks*512,inode=st.st_ino,
                              mtime_ns=st.st_mtime_ns,sha256=record['sha256'],backup=target['name']))
        return items,blocked

    def compacted_original(self,name,n):
        """The reason that keeps a file whose segment the compaction has passed, or None. The gzip file gives its bytes again."""
        seal=self.state['archives'][seg(n)]
        try:
            packed=self.read(seg(n)+'.gz')
            check(digest(packed)==seal['compressed_sha256'],'archive changed')
            original=self.read(name)
            check(digest(original)==seal['sha256'],'original changed')
            check(gzip.decompress(packed)==original,'the archive holds other bytes')
            for line in original.splitlines():
                self.blob(json.loads(line))
        except (OSError,ValueError,EOFError,zlib.error) as error:
            return 'absent archive' if isinstance(error,FileNotFoundError) else str(error)

    def preview(self,keep=()):
        """The removable files. keep: names of files that the caller keeps."""
        self.held=None
        passed=position(self.pointer('compaction'))
        sizes=self.inspect()
        items=[]
        blocked=[]
        state=self.state
        for name,n in sorted(state['copies'].items() | {(seg(i),i) for i in range(1,state['active'])}):
            if name not in sizes:
                continue
            seal=state['archives'].get(seg(n))
            job=next((j for j in state['jobs'].values() if n in j['segments']),None)
            reason=None
            if str(n) in state['holds']:
                reason='open investigation'
            elif not seal:
                reason='only original'
            elif name in keep:
                reason=KEPT
            elif passed>=(n,state['cursors'][seg(n)]['count']):
                reason=self.compacted_original(name,n)
            elif not job or job['state']!='success' or not job['improvement'] or job['improvement']['status']!='closed':
                reason='unresolved handoff or improvement'
            elif not evidence_verified(job['improvement']):
                reason='closed result without verified evidence'
            else:
                receipt=job['receipts'].get(str(n),{})
                check(receipt.get('complete') and receipt['archive_sha256']==seal['compressed_sha256']
                      and receipt['recovered_sha256']==seal['sha256'] and receipt['records_read']==seal['records'],
                      'incomplete read receipt')
                check(digest(self.read(seg(n)+'.gz'))==seal['compressed_sha256'],'archive changed')
                original=self.read(name)
                check(digest(original)==seal['sha256'],'original changed')
                for line in original.splitlines():
                    row=json.loads(line)
                    if 'payload' in row:
                        self.blob(row)
            reason=reason or self.blocked_use(name)
            if reason:
                blocked.append(dict(path=name,reason=reason))
                continue
            st=self.info(name)
            items.append(dict(path=name,bytes=st.st_size,allocated_bytes=st.st_blocks*512,
                              inode=st.st_ino,mtime_ns=st.st_mtime_ns,sha256=seal['sha256'],backup=seg(n)+'.gz'))
        more,kept=self.joined_results(sizes,keep)
        items+=more
        blocked+=kept
        return dict(**(dict(keep=sorted(keep)) if keep else {}),store=state['id'],state_sha256=digest(self.read('state.json')),
                    files=sizes,items=items,blocked=blocked,protected=self.protected(),
                    bytes=sum(i['bytes'] for i in items),allocated_bytes=sum(i['allocated_bytes'] for i in items))

    def apply(self, plan):
        check(plan == self.preview(plan.get('keep',())), 'stale or edited cleanup plan')
        self.held=None      # a file that a process opened after the preview stays
        with contextlib.ExitStack() as stack:
            handles = [(i,stack.enter_context(self.locked(i['path']))) for i in plan['items']]
            for i,fd in handles:
                name = i['path']
                check(os.path.samestat(self.info(name),os.fstat(fd)) and
                      digest(os.pread(fd, i['bytes'], 0)) == i['sha256'], 'changed cleanup target')
                backups = {r['name']: r['sha256'] for r in self.state.get('results', [])}
                backups.update((n+'.gz', a['compressed_sha256']) for n, a in self.state['archives'].items())
                check(digest(self.read(i['backup'])) == backups[i['backup']],
                      'backup no longer matches')
            for i,fd in handles:
                check(os.path.samestat(self.info(i['path']), os.fstat(fd)), 'target replaced')
                os.unlink(i['path'],dir_fd=self.fd)
            os.fsync(self.fd)
        return dict(removed=[i['path'] for i in plan['items']],bytes=plan['bytes'])

    def extract(self, review):
        check(set(review)-{'accept','private_terms'}=={'ref','text','reviewer','sha256','store'}, 'invalid review')
        for key in ('accept','private_terms'):
            check(isinstance(review.get(key,[]),list) and all(isinstance(value,str) for value in review.get(key,[])),
                  'invalid review: '+key+' is a list of texts')
        check(review['store']==self.state['id'], 'wrong store')
        i,j = map(int,review['ref'].split(':'))
        check(j>=1 and str(i) not in self.state['holds'], 'invalid or held reference')
        check(1<=i<=self.state['active'],'unknown segment')
        rows=self.committed(i)
        check(j<=len(rows),'unknown reference')
        row=self.blob(json.loads(rows[j-1]))
        check(row['scope']=='COMMON' and row['kind']=='finding','only COMMON findings')
        check(review['reviewer'].strip() and review['reviewer'] != row['author'],'separate review required')
        text=review['text']
        check(text.strip() and text in row['text'] and digest(text.encode())==review['sha256'],
              'unapproved or changed extract')
        return dict(classification='COMMON',text=text,sha256=review['sha256'],**privacy(review,row.get('project')))



def privacy(review,project):
    """Stop at private text that the review does not accept. An installation without the functions of the test says so."""
    try:
        spec=importlib.util.spec_from_file_location('verified_improvement_share',Path(__file__).resolve().with_name('share.py'))
        share=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(share)
        rows=share.private_text(dict(text=review['text']),Path.cwd(),
                                [*review.get('private_terms',[]),*share.project_names(project or '')])
    except (ImportError,FileNotFoundError) as error:
        return dict(privacy=f'not checked: {error}')
    left=[row for row in rows if row['accept'] not in review.get('accept',[])]
    check(not left,'private text. '+'; '.join(f"line {row['line']}: {row['rule']}"
          +(f" (code {row['accept']})" if row['accept'] else '') for row in left)
          +'. When a line with a code is not private, add the code to the key accept of the review')
    return {}


EMPTY=digest(b'')
COMPACT_LEASE='compact.lock'
# The readers that each log names. A caller can add a further one with `advance`.
READERS=('compaction','improvement','status','sharing')
COMPACT_AFTER=100
JOIN=4      # live results of one level that join into one result of the next level
PAGE=1000
PLAIN_READER=dict(model='google/byt5-small',tokenizer='byt5',framing='independent-jsonl',
                  context=65536,instructions=4096,inputs=8192,output=8192)
STATES=('not started','not fixed','running','not confirmed','partly fixed','fixed','obsolete')
ENDED=('fixed','obsolete')
REPAIRS=('confirmed','unconfirmed','not fixed','open')     # an earlier entry names the state not fixed with the word open


def position(ref):
    """The segment and the ordinal of a reference. An absent pointer stands before the first entry."""
    if ref is None:
        return 0,0
    match=re.fullmatch(r'([1-9]\d*):([1-9]\d*)',str(ref))
    check(match,'invalid reference '+str(ref))
    return int(match[1]),int(match[2])


def cursor(st):
    return dict(bytes=0,count=0,tokens=0,chain=EMPTY,inode=st.st_ino,ino_time=st.st_ctime_ns,first=None,last=None)


def extend(chain,line):
    return digest(bytes.fromhex(chain)+line)


def verify_stat(c,st):
    check(c['inode']==st.st_ino and c['ino_time']==st.st_ctime_ns and c['bytes']==st.st_size,
          'unexpected prior modification; preserve original and investigate')


def allowance(config):
    for name in ('context','instructions','inputs','output'):
        check(type(config[name]) is int and config[name]>=0,'invalid token reserve '+name)
    value=config['context']-sum(config[n] for n in ('instructions','inputs','output'))
    check(value>0,'no available reader tokens')
    return value


def tokenizer(config):
    allowance(config)
    check(config.get('framing')=='independent-jsonl','unsupported reader framing')
    if config.get('tokenizer')=='byt5' and config['model'] in (
            'google/byt5-small','google/byt5-base','google/byt5-large','google/byt5-xl','google/byt5-xxl'):
        # ByT5 tokenizes UTF-8 bytes directly. The reader supplies one EOS per frame.
        return lambda data: len(data)+1
    if config.get('tokenizer')=='huggingface-json':
        try:
            from tokenizers import Tokenizer
        except ImportError as error:
            raise ValueError('unsupported tokenizer: install the matching local tokenizers runtime') from error
        raw=Path(config['path']).read_bytes()
        check(digest(raw)==config['sha256'] and config['model'].strip(),'tokenizer/model pin mismatch')
        tok=Tokenizer.from_str(raw.decode())
        tok.no_truncation()
        tok.no_padding()
        return lambda data: len(tok.encode(data.decode(),add_special_tokens=True).ids)
    raise ValueError('unsupported reader/model tokenizer; select a verified tokenizer explicitly')


# Fields that describe the observed failure of a candidate. Each one is optional bounded text.
CANDIDATE_TEXT=('first_failing_step','expected_behavior','counterexample')
CANDIDATE_TEXT_LIMIT=2000


KINDS=('decision','failure','test','finding','interaction','correction','conflict')
NOT_SUPPLIED='not supplied'      # the author of an entry that names no author


def faults(row,dated=False):
    """Each wrong field of an event with its reason. The next fault can depend on the correction of the one before."""
    for name in ('author','text'):
        if not (isinstance(row.get(name),str) and row[name].strip()):
            yield name,'missing '+name
    if row.get('kind') not in KINDS:
        yield 'kind','bad kind'
    if row.get('scope') not in ('PROJECT','LOCAL','COMMON'):
        yield 'scope','invalid scope'
    allowed={'event_id','author','text','kind','scope','case','project','component','subject','conditions','units',
             'versions','outcome','signal','refs','repair','original_needed','candidate','replay_tests','sources','cause','same_cause_as',*CANDIDATE_TEXT}
    if dated:
        allowed.add('date')
    for key in sorted(set(row)-allowed,key=str):
        yield key,'unrecognized event fields'
    for key in ('event_id','case','project','component','subject','repair','candidate'):
        if key in row and not (isinstance(row[key],str) and row[key].strip()):
            yield key,'invalid '+key
    for key in CANDIDATE_TEXT:
        if key in row and not (isinstance(row[key],str) and row[key].strip() and len(row[key])<=CANDIDATE_TEXT_LIMIT):
            yield key,'invalid '+key+f': a text of at most {CANDIDATE_TEXT_LIMIT} characters'
    if 'cause' in row and not (isinstance(row['cause'],str) and row['cause'].strip() and len(row['cause'].splitlines())==1
                               and len(row['cause'])<=CANDIDATE_TEXT_LIMIT):
        yield 'cause',f'invalid cause: one line of at most {CANDIDATE_TEXT_LIMIT} characters'
    if 'same_cause_as' in row and not re.fullmatch(r'[1-9]\d*:[1-9]\d*',str(row['same_cause_as'])):
        yield 'same_cause_as','invalid same_cause_as: the reference of an entry, such as 1:7'
    if row.get('kind')=='interaction':
        if row.get('signal') not in ('correction','repetition','insistence','confusion','unreadability','frustration'):
            yield 'signal','explicit user signal required'
        refs=row.get('refs',{})
        typed=isinstance(refs,dict) and isinstance(refs.get('request'),str) and refs['request'].strip()
        if not typed or set(refs)-{'request','action','correction','result'}:
            yield 'refs','request and typed refs required'
        if row.get('repair') not in REPAIRS:
            yield 'repair','missing repair state'
        if row.get('repair')=='confirmed' and not (typed and refs.get('result')):
            yield 'repair','confirmation needs a result reference'
    if row.get('candidate')=='skill' and not row.get('replay_tests'):
        yield 'candidate','skill candidate needs replay tests'
    if row.get('candidate')=='knowledge' and not all(
            isinstance(row.get(k),list) and row[k] and all(isinstance(x,str) and x for x in row[k]) for k in ('sources','versions')):
        yield 'candidate','knowledge candidate needs source/version'


def validate_event(row,dated=False):
    check(isinstance(row,dict),'expected an event object')
    row.setdefault('scope','PROJECT')
    for _,reason in faults(row,dated):
        raise ValueError(reason)


def field_line(name,value):
    """The line of the text that holds a wrong field. A text stands as the writer gave it, and each other value stands as JSON."""
    shown=value if isinstance(value,str) and value.strip() else json.dumps(value,ensure_ascii=False,sort_keys=True)
    try:
        shown.encode()
    except UnicodeEncodeError:
        shown=json.dumps(value)
    name=str(name)
    return f'field {name if name and name.isprintable() else json.dumps(name)}: {shown}'


def storable(event):
    """The entry that the log stores for an event, and each wrong field with its reason.

    A wrong field goes into the text, so each version of this program reads the entry. An event without a text or a kind stops.
    """
    check(isinstance(event,dict),'expected an event object')
    row=dict(event)
    row.setdefault('scope','PROJECT')
    moved={}
    wrong={}
    def wrong_fields():
        for name in sorted(set(row)-{'text','kind'},key=str):
            try:
                encode(row[name])
            except (TypeError,ValueError) as error:
                yield name,f'invalid {name}: {error}'
        yield from faults(row)
    while fault:=next(wrong_fields(),None):
        name,reason=fault
        check(name not in ('text','kind'),f"{reason}. An entry needs a text and one of the kinds {', '.join(KINDS)}")
        if name in row:
            moved[name]=row.pop(name)
            reason+='. The text of the entry holds the value'
        elif name!='author':
            # Only an interaction needs a field that the event does not hold.
            moved['kind']=row['kind']
            row['kind']='finding'
            wrong['kind']=f"an interaction needs signal, refs and repair, and {name} is absent. The log stores a finding"
        if name=='author':
            row['author']=NOT_SUPPLIED
            reason+=f'. The entry holds the author "{NOT_SUPPLIED}"'
        if name=='scope':
            row['scope']='PROJECT'
        wrong.setdefault(name,reason)
    if row['scope']=='COMMON' and wrong.keys()&{'author','kind'}:
        # A share needs a reviewer who is not the author, and it takes no interaction. Neither one is certain here.
        moved['scope']=row['scope']
        row['scope']='PROJECT'
        wrong['scope']='COMMON needs an author and a complete kind. The log stores PROJECT'
    row['text']='\n'.join((row['text'],*(field_line(name,moved[name]) for name in sorted(moved,key=str))))
    return row,[dict(field=str(name),reason=reason) for name,reason in wrong.items()]


def summary(row,ref):
    fields=('kind','scope','case','project','component','subject','conditions','units','versions','outcome',
            'signal','refs','repair','original_needed','candidate','replay_tests','sources')
    item={k:row[k] for k in fields if k in row}
    return dict(item,ref=ref,date=row['date'],summary=row['text'].splitlines()[0][:160])


def merge(records):
    groups={}
    for row in records:
        # Distinguish revision, conditions, conflict and correction. Only the owner’s
        # explicit subject links related events; unlabelled occurrences stay separate.
        key=encode({k:row.get(k) for k in ('case','project','component','scope','kind','subject',
                       'signal','repair','units','conditions','versions','outcome')})
        key+=(b'' if row.get('subject') else row['ref'].encode())
        groups.setdefault(key,[]).append(row)
    return [dict(count=len(v),refs=[r['ref'] for r in v],occurrences=v) for v in groups.values()]


CONTEXT=('project','scope','component','units','conditions')
KEPT=('kind','case','cause','subject','versions','outcome','signal','repair','candidate','same_cause_as')


ISSUE_KINDS=('failure','correction','interaction')
SAME_ENTRY=re.compile(r'\bentry "([^"\n]+)"([^.\n]*?)\bsame\b',re.I)


def normal(text):
    """One form for equal words. A capital letter can change a value, so 5 mW is not 5 MW, and 10² is not 102.

    Two capital forms change no word: the first letter of a sentence, and a word of four or more capital letters. After a digit each
    letter stays, because a unit can stand there.
    """
    parts=[char if unicodedata.decomposition(char).startswith(('<super>','<sub>','<fraction>')) else unicodedata.normalize('NFKC',char)
           for char in unicodedata.normalize('NFC',text)]
    words=' '.join(''.join(parts).split())
    def lower(match):
        word=match[0]
        before=words[:match.start()].rstrip()
        first=not before or before[-1] in '.!?:'
        if not word.isalpha() or before[-1:].isdigit():
            return word
        return word.lower() if word.isupper() and len(word)>3 or first and (
            word in ('A','An','In','On','At','It','If','No','To') or len(word)>2 and word[1:].islower()) else word
    return re.sub(r'\w+',lower,words)


def issue(subject):
    """The words of a subject that names an issue, without capital letters and plural. A name of one or two words is an object."""
    words=re.findall(r'\w+',unicodedata.normalize('NFKC',subject).casefold())
    return ' '.join(w[:-1] if len(w)>3 and w.endswith('s') and not w.endswith('ss') else w for w in words) if len(words)>2 else None


def named_entries(row):
    """The subjects that the text names as the same issue: Entry "SUBJECT" shows the same failure."""
    if row['kind'] not in ISSUE_KINDS:
        return []
    found=[issue(m[1]) for m in SAME_ENTRY.finditer(row['text']) if not re.search(r"\b(?:not|no|never|other)\b|n['’]t\b",m[2])]
    return list(dict.fromkeys(name for name in found if name))


FIELD_LINES=re.compile(r'(?:\nfield (?:"[^\n]*"|[^\s:]+): [^\n]*)+\Z')


def compact_row(ref,row):
    """What a compaction result keeps of one entry. The original stays in its segment.

    The lines of the wrong fields (field_line) at the end of a text state no cause. They stand in `fields`, so repeats of one error join.
    """
    said=FIELD_LINES.sub('',row['text'])
    added=row['text'][len(said):].split('\n')[1:]
    content={k:v for k,v in row.items() if k!='date'}
    return dict({k:row[k] for k in (*CONTEXT,*KEPT,'event_id') if row.get(k) is not None},ref=ref,date=row['date'],
                sha256=digest(encode(content))[:32],text_sha256=digest(normal(said).encode())[:32],
                text=' '.join(said.split()),**(dict(fields=added) if added else {}),**({'same_as':names} if (names:=named_entries(row)) else {}))


def row_refs(row):
    return [row['ref'],*row.get('duplicates',[])]


def unique_events(rows):
    """Join each repeated event into its first entry. Return the rows and the references of each event ID with other content."""
    kept=[]
    first={}
    contents={}
    for row in sorted(rows,key=lambda r:position(r['ref'])):
        ident=row.get('event_id')
        if ident:
            contents.setdefault(ident,{}).setdefault(row['sha256'],row['ref'])
            earlier=first.get((ident,row['sha256']))
            if earlier:
                refs=set(row_refs(earlier)+row_refs(row))-{earlier['ref']}
                earlier['duplicates']=sorted(refs,key=position)
                continue
        row=dict(row)
        kept.append(row)
        if ident:
            first[ident,row['sha256']]=row
    return kept,{ident:sorted(refs.values(),key=position) for ident,refs in contents.items() if len(refs)>1}


def gather(rows):
    """Lists of rows with one cause, and each link that joins nothing.

    Rows of one context join by an equal cause, complete text or issue in the subject. A case and a link between two entries also
    join two components, because the author names the same thing in both.
    """
    parent=list(range(len(rows)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    seen={}
    places={ref:i for i,row in enumerate(rows) for ref in row_refs(row)}
    contexts=[encode([row.get(k) for k in CONTEXT]) for row in rows]
    wide=[encode([row.get(k) for k in CONTEXT if k!='component']) for row in rows]
    issues={}
    idle=[]
    for i,row in enumerate(rows):
        keys=[(contexts[i],'text',row['text_sha256'])]
        if row.get('cause'):
            keys.append((contexts[i],'cause',normal(row['cause'])))
        if row.get('case'):
            keys.append((wide[i],'case',row['case']))
        name=issue(row['subject']) if row.get('subject') and row['kind'] in ISSUE_KINDS else None
        if name:
            keys.append((contexts[i],'issue',name))
            issues.setdefault((wide[i],name),i)
        links=[seen.setdefault(key,i) for key in keys]
        ref=row.get('same_cause_as')
        if ref:
            other=places.get(ref)
            if other is None or wide[other]!=wide[i]:
                idle.append(dict(ref=row['ref'],same_cause_as=ref,reason='the groups hold no such entry' if other is None else
                    'different '+', '.join(k for k in CONTEXT if k!='component' and rows[other].get(k)!=row.get(k))))
            else:
                links.append(other)
        for link in links:
            a,b=sorted((root(i),root(link)))
            parent[b]=a
    for i,row in enumerate(rows):
        for name in row.get('same_as',[]):
            other=issues.get((wide[i],name))
            if other is not None:
                a,b=sorted((root(i),root(other)))
                parent[b]=a
    groups={}
    for i,row in enumerate(rows):
        groups.setdefault(root(i),[]).append(row)
    return list(groups.values()),idle


def shared_context(group):
    return {k:group[0][k] for k in CONTEXT if k in group[0] and all(k in row and row[k]==group[0][k] for row in group)}


def pack(rows):
    """The groups of a compaction result. A group states its shared context once, and `unpack` gives the rows back."""
    packed=[]
    for group in gather(unique_events(rows)[0])[0]:
        context=shared_context(group)
        packed.append(dict(context=context,**counted(group)[0],entries=[{k:v for k,v in row.items() if k not in context} for row in group]))
    return packed


def unpack(groups):
    return [dict(group['context'],**row) for group in groups for row in group['entries']]


def defect_state(row):
    value=' '.join(row['outcome'].casefold().split()) if isinstance(row.get('outcome'),str) else None
    return value if value in STATES else None


def counted(rows):
    """The counter of one group, its defects with the present state and the history of each one, and each return after an end.

    An entry without a case that ends its `same_cause_as` ends the defect of that entry, or each earlier defect without a case.
    """
    defects={}
    occurrences=[]
    returns=[]
    ended=False
    keys={}
    named=set()    # a test or a decision without a state names no defect
    for row in rows:
        key=row.get('case') or row['ref']
        state=defect_state(row)
        linked=keys.get(row.get('same_cause_as')) if not row.get('case') and state in ENDED else None
        keys.update((ref,linked or key) for ref in row_refs(row))
        if linked:
            for defect in [defects[linked]] if defects[linked]['case'] else [d for d in defects.values() if not d['case']]:
                defect['state']=state
                defect['history'].append(dict(ref=row['ref'],date=row['date'],state=state))
            named.add(linked)
            ended=True
            continue
        new=key not in defects
        defect=defects.setdefault(key,dict(case=row.get('case'),state=None,history=[]))
        before=defect['state']
        if before in ENDED and row.get('case') and row.get('outcome') is None and row['kind'] not in ('correction','test','decision'):
            state='not fixed'
        # An entry without a state reports the defect again. A correction without a state does not.
        # A second correction after a return is no occurrence.
        again=(state==before and state not in ENDED) or (state is None and row['kind']!='correction') or (before in ENDED and state not in (*ENDED,None))
        if row['kind'] not in ('test','decision') and (new or again):
            occurrences.append(row)
            named.add(key)
            if ended and state not in ENDED:
                returns.append(dict(ref=row['ref'],date=row['date'],case=row.get('case')))
                ended=False
        ended=ended or state in ENDED
        if state:
            named.add(key)
            defect['state']=state
            defect['history'].append(dict(ref=row['ref'],date=row['date'],state=state))
    dates=[row['date'] for row in occurrences]
    return dict(count=len(dates),first=dates[0] if dates else None,last=dates[-1] if dates else None),[d for key,d in defects.items() if key in named],returns


def cause_groups(rows):
    """One reply row for each cause, with the highest count first, the rows, and each link that joins nothing."""
    rows,conflicts=unique_events(rows)
    found=[]
    gathered,idle=gather(rows)
    for group in gathered:
        counter,defects,returns=counted(group)
        states={}
        for defect in defects:
            key=defect['state'] or 'no state'
            states[key]=states.get(key,0)+1
        kinds={}
        for row in group:
            kinds[row['kind']]=kinds.get(row['kind'],0)+1
        found.append(dict(counter,cause=next((r['cause'] for r in group if r.get('cause')),group[0]['text']),
            component=group[0].get('component'),components=list(dict.fromkeys(r['component'] for r in group if r.get('component'))),
            context=shared_context(group),states=states,defects=defects,returns=returns,
            refs=[r['ref'] for r in group],duplicates=[ref for r in group for ref in r.get('duplicates',[])],
            conflicts=[dict(event_id=i,refs=conflicts[i]) for i in dict.fromkeys(r.get('event_id') for r in group) if i in conflicts],
            kinds=kinds,candidate=any(r.get('candidate') for r in group) or
                counter['count']>=2 and any(d['state'] not in ENDED for d in defects)))
    found.sort(key=lambda g:position(g['refs'][0]))
    found.sort(key=lambda g:-g['count'])
    return found,rows,idle


NEAR_START=160      # The results of an earlier version keep this many characters of a text.


def near(groups,rows=()):
    """Groups of one context with a similar text. A proposal: nothing joins them.

    Each row starts with one group and lists each later group that shares at least 0.6 of its words. A group stands in the row with
    the highest share. The reply thus grows with the groups and not with their pairs. A group without a stated cause gives the
    start of its text, so an earlier result with a cut text and a new result with the complete text stay comparable.
    """
    texts={row['ref']:row['text'] for row in rows if not row.get('cause')}
    starts=[group['cause'][:NEAR_START] if texts.get(group['refs'][0])==group['cause'] else group['cause'] for group in groups]
    # An ID of an event or a record is no word of the text.
    words=[{w for w in re.findall(r'\w+',normal(start).casefold()) if len(w)<8 or not re.search(r'\d',w)} for start in starts]
    number={}
    for found in words:
        for word in found:
            number[word]=number.get(word,0)+1
    places={}
    rows={}
    for i,(group,found) in enumerate(zip(groups,words)):
        # Two sets with this share have a common word among the rarest 0.4 of each one, so few rows need a comparison.
        rare=sorted(found,key=lambda word:(number[word],word))[:int(.4*len(found))+1]
        context=encode([group['context'],group['component']])
        others={j for word in rare for j in places.get((context,word),())}
        share,first=max(((len(found&words[j])/len(found|words[j]),-j) for j in others),default=(0,0))
        if share>=.6:
            rows.setdefault(-first,[]).append((i,share))
        else:
            for word in rare:
                places.setdefault((context,word),[]).append(i)
    found=[dict(refs=[groups[i]['refs'][0] for i in (first,*(i for i,_ in others))],groups=len(others)+1,shared=round(min(s for _,s in others),2))
           for first,others in rows.items()]
    return sorted(found,key=lambda row:(-row['groups'],position(row['refs'][0])))


def signal_counts(rows):
    signals={}
    for row in rows:
        if row.get('signal'):
            item=signals.setdefault(row['signal'],{'count':0,'confirmed':0,'unconfirmed':0,'not fixed':0,'refs':[]})
            item['count']+=1
            if row.get('repair') in REPAIRS:
                item['not fixed' if row['repair']=='open' else row['repair']]+=1
            item['refs'].append(row['ref'])
    return signals


def result_file(store_id,level,rows,entries):
    refs=sorted((ref for row in rows for ref in row_refs(row)),key=position)
    first,last=refs[0],refs[-1]
    data=encode(dict(store=store_id,level=level,first=first,last=last,entries=entries,groups=pack(rows)))
    name=f"compaction-L{level}-{first.replace(':','.')}-{last.replace(':','.')}-{digest(data)}.json"
    return data,dict(name=name,level=level,first=first,last=last,entries=entries,sha256=digest(data),joined_into=None)


def damage(record,reason,state):
    return dict(result=record['name'],first=record['first'],last=record['last'],entries=record['entries'],reason=reason,state=state)


def compact(root, *, before_write=None):
    """Compact verified ranges past the reader position and advance only across continuous coverage.

    An absent or changed result file gets its rows from the original entries again. When these entries are damaged too, this
    result alone stays out.
    """
    lease=None
    readfd=None
    try:
        with directory(root) as fd:
            if before_write is not None:
                before_write()
            store=load(fd)
            store.inspect()
            if COMPACT_LEASE not in os.listdir(fd):
                store.put(COMPACT_LEASE,b'')
            store.info(COMPACT_LEASE)
            lease=os.open(COMPACT_LEASE,os.O_RDWR|os.O_NOFOLLOW,dir_fd=fd)
            try:
                fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                return dict(state='running',read=0,pointer=store.pointer('compaction'),results=[],joined=[])
            if before_write is not None:
                before_write()
            adoption_blocked=[]
            adopted=[]
            intent=store.state.get('intent') or {}
            if intent.get('kind')=='adopt_segment':
                try:
                    adopted.append(store.recover())
                except (OSError,ValueError,KeyError,TypeError) as error:
                    adoption_blocked.append(dict(source=intent['source'],reason=str(error)))
                    store.state=load(fd).state
            else:
                store.recover()
            if not store.state.get('intent'):
                new_adoptions,blocked=store.adopt_segments()
                adopted.extend(new_adoptions)
                adoption_blocked.extend(blocked)
            readfd=os.open('.',os.O_RDONLY|os.O_DIRECTORY,dir_fd=fd)
            view=Store(readfd)
            view.state=json.loads(encode(store.state))
        # The lease spans this phase. Writers append while it runs.
        pointer=view.pointer('compaction')
        diagnostics=[]
        covered=sorted((position(r['first']),position(r['last'])) for r in view.live())
        entries=view.after(pointer,diagnostics=diagnostics,covered=covered)
        results=[dict(r) for r in view.state.get('results',[])]
        files=[]
        contents={}
        def write(level,rows,count):
            data,record=result_file(view.state['id'],level,rows,count)
            files.append((record['name'],data))
            contents[record['name']]=unpack(json.loads(data)['groups'])
            return record
        repaired=[]
        damaged=[]
        for old in [r for r in results if not r['joined_into']]:
            rows,reason=view.sound_rows(old)
            if rows is None:
                damaged.append(damage(old,reason,'not readable'))
                continue
            contents[old['name']]=rows
            if reason:
                record=write(old['level'],rows,old['entries'])
                repaired.append(record['name'])
                if record['name']!=old['name']:
                    old['joined_into']=record['name']
                    results.append(record)
        for run in view.contiguous(entries):
            results.append(write(0,[compact_row(ref,row) for ref,row in run],len(run)))
        joined=[]
        for level in range(max((r['level'] for r in results),default=0)+2):
            while small:=view.neighbours([r for r in results if r['level']==level and not r['joined_into'] and r['name'] in contents]):
                record=write(level+1,[row for r in small for row in contents[r['name']]],sum(r['entries'] for r in small))
                for r in small:
                    r['joined_into']=record['name']
                    joined.append(r['name'])
                results.append(record)
        advanced=pointer
        live=sorted((r for r in results if not r['joined_into']),key=lambda r:position(r['first']))
        for record in live:
            if position(record['last'])<=position(advanced):
                continue
            if (record['name'] not in contents or
                    position(record['first'])>position(advanced) and view.waiting(advanced)!=view.waiting(record['first'])+1):
                break
            advanced=record['last']
        pending=sum(d['entries'] for d in diagnostics if d['state']=='pending')
        pending+=sum(min(d['entries'],view.waiting(advanced)-view.waiting(d['last']))
                     for d in damaged if position(d['last'])>position(advanced))
        reply=dict(state='partial' if pending else 'compacted' if entries else 'repaired' if repaired else 'nothing waits',
                   read=len(entries), pointer=advanced, results=[name for name,_ in files],joined=joined,
                   repaired=repaired,damaged=damaged,diagnostics=diagnostics,pending=pending,
                   coverage=[{k:r[k] for k in ('first','last','entries','name')} for r in live if r['name'] in contents])
        if adopted or adoption_blocked:
            reply['adoption']=dict(adopted=adopted,blocked=adoption_blocked)
        if not files and advanced==pointer:
            return reply
        with directory(root) as fd:
            store=load(fd)
            check(store.pointer('compaction')==pointer,'another program moved the pointer compaction')
            store.room(sum(len(data) for _,data in files)+len(encode(results))+len(encode(store.state))+4096)
            for name,data in files:
                if before_write is not None:
                    before_write()
                store.put(name,data)
            # One write publishes the results and the pointer. A stop before it leaves files that no record names.
            store.state['results']=results
            if advanced!=pointer:
                store.move('compaction',advanced)
            if before_write is not None:
                before_write()
            store.save()
        return reply
    finally:
        for fd in (readfd,lease):
            if fd is not None:
                os.close(fd)


def compaction_due(store):
    mark=store.state.get('compact_after')
    return bool(mark) and store.waiting(store.pointer('compaction'))>=mark


def groups_reply(store,state,after,limit,near_after=0):
    check(state is None or state in STATES,'unknown state; the states are '+', '.join(STATES))
    check(after>=0 and near_after>=0,'invalid --after or --near-after')
    stored=[]
    damaged=[]
    for record in store.live():
        rows,reason=store.sound_rows(record)
        stored+=rows or []
        if reason:
            damaged.append(damage(record,reason,'not readable' if rows is None else 'read from the original entries'))
    found,rows,idle=cause_groups(stored)
    similar=near(found,rows)
    chosen=[g for g in found if state is None or state in g['states']]
    def part(items,start):
        page=items[start:] if limit is None else items[start:start+limit]
        return page,start+len(page) if start+len(page)<len(items) else None
    page,more=part(chosen,after)
    pairs,near_more=part(similar,near_after)
    reply=dict(total=len(chosen),shown=len(page),next=more,pointer=store.pointer('compaction'),
               waiting=store.waiting(store.pointer('compaction')),signals=signal_counts(rows),near=pairs,near_total=len(similar),
               near_next=near_more,links_without_effect=idle,damaged=damaged,groups=page)
    texts=[]
    option=f' --state {json.dumps(state)}' if state else ''
    if more is not None:
        texts.append(f"{len(page)} of {len(chosen)} groups. Next call: groups{option} --after {more}")
    if near_more is not None:
        texts.append(f"{len(pairs)} of {len(similar)} rows of similar groups. Next call: groups --near-after {near_more}")
    if any(d['state']=='not readable' for d in damaged):
        texts.append(f"The groups leave out {sum(d['entries'] for d in damaged if d['state']=='not readable')} entries. damaged names them")
    if texts:
        reply['text']='. '.join(texts)
    return reply


def compress_closed(store):
    """Compress each closed segment that the pointer `compaction` has passed. A refused segment stops no other one."""
    done=[]
    skipped=[]
    pending=store.state.get('pending_archive')
    if pending:
        done.append(store.finish_compress(int(pending['name'][8:16]))['segment'])
        store.finish_boundary()
    passed=position(store.pointer('compaction'))
    for n in range(1,store.state['active']):
        name=seg(n)
        reason=None
        if n in done:
            continue
        if name in store.state['archives']:
            reason='already compressed'
        elif passed<(n,store.state['cursors'][name]['count']):
            reason='the pointer compaction has not passed this segment'
        else:
            try:
                store.compress(n)
                store.finish_boundary()
            except (ValueError,OSError,KeyError,TypeError) as error:
                reason=str(error)
                store.state=load(store.fd).state
                if store.state.get('pending_archive'):
                    skipped.append(dict(segment=n,reason=reason))
                    break
        if reason:
            skipped.append(dict(segment=n,reason=reason))
        else:
            done.append(n)
    return dict(compressed=done,skipped=skipped)


def salvage(store,n,seal):
    """Return recoverable complete JSON lines even after malformed JSON or gzip damage."""
    errors=[]
    rows=[]
    packed=b''
    raw=bytearray()
    valid_stream=False
    try:
        packed=store.read(seg(n)+'.gz')
        dec=zlib.decompressobj(16+zlib.MAX_WBITS)
        for start in range(0,len(packed),32768):
            chunk=packed[start:start+32768]
            backup=dec.copy()
            try:
                raw.extend(dec.decompress(chunk,max(1,seal['bytes']+1-len(raw))))
                check(len(raw)<=seal['bytes'],'expanded beyond recorded original size')
            except zlib.error:
                # Recover up to the precise failing byte within this chunk.
                dec=backup
                for b in chunk:
                    raw.extend(dec.decompress(bytes([b]),max(1,seal['bytes']+1-len(raw))))
                    check(len(raw)<=seal['bytes'],'expanded beyond recorded original size')
                raise
        valid_stream=dec.eof and not dec.unused_data
        if not valid_stream:
            errors.append('truncated or trailing gzip data')
    except (OSError,zlib.error,ValueError) as error:
        errors.append(str(error))
    bad=0
    for pos,line in enumerate(bytes(raw).splitlines(keepends=True),1):
        try:
            check(line.endswith(b'\n'),'partial line')
            row=store.blob(json.loads(line))
            validate_event(row,dated=True)
            rows.append(summary(row,f'{n}:{pos}'))
        except (ValueError,KeyError,TypeError,OSError) as error:
            bad+=1
            if bad<=10:
                errors.append(f'line {pos}: {error}')
    archive_sha=digest(packed)
    raw_sha=digest(raw)
    if archive_sha!=seal['compressed_sha256'] or raw_sha!=seal['sha256'] or len(raw)!=seal['bytes']:
        errors.append('size or digest mismatch')
    if len(rows)!=seal['records']:
        errors.append('record count mismatch')
    return rows,dict(segment=n,expected=seal['records'],records_read=len(rows),unreadable=max(0,seal['records']-len(rows)),
                     read_percent=round(100*len(rows)/seal['records'],4) if seal['records'] else None,
                     malformed_lines=bad,archive_sha256=archive_sha,recovered_sha256=raw_sha,complete=valid_stream and not errors,errors=errors)


def load(fd):
    store=Store(fd)
    store.state=json.loads(store.read('state.json'))
    check(store.state.get('format')==2,'legacy 0.4.4 store preserved; use its original reader or initialize a new destination')
    return store


def records_for(store,n):
    name=seg(n)
    idx='index-'+name+'.json'
    if idx in store.state['indexes']:
        data=store.read(idx)
        check(digest(data)==store.state['indexes'][idx],'index digest mismatch: '+idx)
        return json.loads(data)
    return store.preindex(n)[1]


def source_resolution(row,config):
    """Find each cited statement in a named edition of the pinned snapshot. No code compares the claim with its text."""
    result=dict(ref=row['ref'],state='unresolved',citations=[])
    try:
        check(config is not None,'no pinned knowledge snapshot configured')
        path=Path(config['path'])
        with path.open('rb') as stream:
            # SQLite resolves the descriptor path at open time. Pin the reader
            # before verifying the digest, while the named inode still exists.
            uri='file:/dev/fd/'+str(stream.fileno())+'?mode=ro&immutable=1'
            with contextlib.closing(sqlite3.connect(uri,uri=True)) as db:
                before = os.fstat(stream.fileno())
                check(os.path.samestat(before, path.stat()), 'snapshot replaced during open')
                check(hashlib.file_digest(stream,'sha256').hexdigest()==config['sha256'],'snapshot digest changed')
                for id_ in row['sources']:
                    hit=db.execute('SELECT s.statement_id,e.edition_id,e.revision,x.locator,e.url,s.statement_text '
                        'FROM source_statement s JOIN document_section x USING(section_id) '
                        'JOIN document_edition e USING(edition_id) WHERE s.statement_id=?',(id_,)).fetchone()
                    check(hit and hit[1] in row['versions'],'unknown statement or edition: '+str(id_))
                    result['citations'].append(dict(zip(('statement','edition','revision','locator','url','statement_text'),hit)))
                after = os.fstat(stream.fileno())
                check((before.st_mtime_ns,before.st_size)==(after.st_mtime_ns,after.st_size),
                      'snapshot changed during lookup')
        used={c['edition'] for c in result['citations']}
        unused=[v for v in row['versions'] if v not in used]
        text='Each cited statement exists in a named edition. No comparison of the claim with statement_text ran.'
        if unused:
            text+=' No cited statement belongs to these editions: '+', '.join(map(str,unused))+'.'
        result.update(state='resolved',kb_sha256=config['sha256'],claim_compared=False,
                      versions_without_source=unused,text=text)
    except (ValueError,OSError,sqlite3.Error,TypeError) as error:
        result.update(reason=str(error),citations=[])
    return result


def evidence_check(items):
    """Read each evidence file of a result and mark it verified, or not verified with the cause."""
    check(isinstance(items,list),'evidence must be a list of objects with path and sha256')
    files=[]
    for item in items:
        row=dict(path=item.get('path'),sha256=item.get('sha256')) if isinstance(item,dict) else dict(path=None,sha256=None)
        cause=None
        if not isinstance(row['path'],str) or not row['path']:
            cause='no path given'
        else:
            path=Path(row['path']).absolute()
            row['file']=str(path)
            try:
                if not path.exists():
                    cause='absent file'
                elif not path.is_file():
                    cause='no regular file'
                elif not row['sha256']:
                    cause='no sha256 given'
                else:
                    with path.open('rb') as stream:
                        if hashlib.file_digest(stream,'sha256').hexdigest()!=row['sha256']:
                            cause='other digest'
            except (OSError,ValueError) as error:
                cause='unreadable file: '+str(error)
        files.append(dict(row,state='not verified',cause=cause) if cause else dict(row,state='verified'))
    return dict(checked=now(),files=files)


def evidence_verified(result):
    return any(f['state']=='verified' for f in (result.get('evidence_check') or {}).get('files',[]))


def evidence_text(result):
    files=(result.get('evidence_check') or {}).get('files',[])
    lines=['Evidence not verified: '+str(f.get('file') or 'evidence without a path')+' ('+f['cause']+').'
           for f in files if f['state']!='verified']
    if not files:
        lines.append('The result names no evidence file.')
    if result['status']=='closed' and not evidence_verified(result):
        lines.append('This closed result has no verified evidence, and the cleanup keeps its segments.')
    return ' '.join(lines) or 'Each evidence file has the given digest.'


def same_closed_result(previous,result):
    """True when result repeats previous and keeps each of its evidence entries. It can add evidence."""
    def claim(row):
        return {k:v for k,v in row.items() if k not in ('evidence','evidence_check')}
    return claim(previous)==claim(result) and all(e in result.get('evidence',[]) for e in previous.get('evidence',[]))


def build_handoff(store,job):
    receipts={}
    records=[]
    for n in job['segments']:
        recovered,receipt=salvage(store,n,store.state['archives'][seg(n)])
        records.extend(recovered)
        receipts[str(n)]=receipt
    context={(r.get('project'),r.get('case'),r.get('component')) for r in records}
    prior=[]
    for n in store.state['order'][:store.state['order'].index(job['segments'][0])]:
        for row in records_for(store,n):
            if (row.get('project'),row.get('case'),row.get('component')) in context:
                prior.append(row)
    all_rows=prior+records
    return dict(classification='PROJECT',store=store.state['id'],new=merge(records),prior=merge(prior),
                reader_accounting=store.state['reader'],sources_and_versions=[
                    dict(ref=r['ref'],sources=r.get('sources'),versions=r['versions'])
                    for r in all_rows if r.get('versions')],
                prior_decisions_tests=[r for r in prior if r['kind'] in ('test','decision')],
                originals_needed=[r['ref'] for r in all_rows if r.get('original_needed')],
                skill_candidates=[r for r in all_rows if r.get('candidate')=='skill'],
                knowledge_candidates=[dict(r,resolution=source_resolution(r,store.state.get('kb')))
                                      for r in all_rows if r.get('candidate')=='knowledge'],
                signals=signal_counts(records),receipts=receipts,archive_count=len(receipts),
                complete_archives=sum(r['complete'] for r in receipts.values()),
                affected_archives=[r['segment'] for r in receipts.values() if not r['complete']],
                unreadable_percent=round(100*sum(r['unreadable'] for r in receipts.values())/
                                         max(1,sum(r['expected'] for r in receipts.values())),4),
                expected=sum(r['expected'] for r in receipts.values()),
                read=sum(r['records_read'] for r in receipts.values()),
                unreadable=sum(r['unreadable'] for r in receipts.values()),
                next_procedure='verified-improvement',decision='OPEN')


def worker(root,key):
    lease=None
    readfd=None
    try:
        with directory(root) as fd:
            store=load(fd)
            job=store.state['jobs'][key]
            pending=store.state.get('pending_archive')
            check(not pending or pending['name'] not in {seg(n) for n in job['segments']},'archive publication pending')
            if job['state']=='success':
                return dict(batch=key,state='success',handoff=job['handoff'])
            lockfile='work-'+key+'.lock'
            if lockfile not in os.listdir(fd):
                store.put(lockfile,b'')
            store.info(lockfile)
            lease=os.open(lockfile,os.O_RDWR|os.O_NOFOLLOW,dir_fd=fd)
            try:
                fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                return dict(batch=key,state='processing')
            job.update(state='processing',attempts=job['attempts']+1)
            store.save()
            readfd=os.open('.',os.O_RDONLY|os.O_DIRECTORY,dir_fd=fd)
            view=Store(readfd)
            view.state=store.state
        # Job lease spans this phase. The writer directory lock has been released.
        try:
            handoff=build_handoff(view,job)
            ok=handoff['complete_archives']==handoff['archive_count']
            error=None
        except (ValueError,OSError,KeyError,EOFError) as exc:
            handoff=None
            error=str(exc)
            ok=False
        with directory(root) as fd:
            store=load(fd)
            job=store.state['jobs'][key]
            if handoff is not None:
                data=encode(handoff)
                store.put('handoff-'+key+'.json',data)
                job.update(handoff=digest(data),receipts=handoff['receipts'])
            job.update(state='success' if ok else 'failure',error=error if error else
                       (None if ok else 'incomplete archive reads; see receipts'))
            store.save()
            return dict(batch=key,state=job['state'],handoff=job.get('handoff'))
    finally:
        if readfd is not None:
            os.close(readfd)
        if lease is not None:
            os.close(lease)


def dispatch(root,*command):
    """Start one command of this log as a detached process. The caller waits for no result."""
    try:
        subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),str(root),*command],
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            close_fds=True,start_new_session=True)
        return 'started'
    except OSError as exc:
        return 'pending: '+str(exc)


def relocate(store,dest,approval):
    check(dest.is_absolute() and str(dest)==approval and '..' not in dest.parts,'exact absolute approved destination required')
    check(not any(j['state']=='processing' for j in store.state['jobs'].values()),'active worker')
    # Compare file identity, so no host needs the path of the open store folder.
    source=os.fstat(store.fd)
    check(not any(p.exists() and os.path.samestat(source,p.stat()) for p in (dest,*dest.parents)),
          'destination inside source store')
    store.inspect()
    with directory(dest,create=True) as fd:
        target=Store(fd)
        target.state=json.loads(encode(store.state))
        sizes=store.usage()
        target.room(sum(sizes.values())+len(encode(target.state))*2+4096)
        for path in sorted(sizes.keys()-{'state.json'}):
            data=store.read(path)
            target.put(path,data)
            check(digest(target.read(path))==digest(data),'relocation mismatch: '+path)
        for name,c in target.state['cursors'].items():
            if name in sizes:
                st=target.info(name)
                c.update(inode=st.st_ino,ino_time=st.st_ctime_ns)
        target.save()
        target.inspect()
        for name in target.state['archives']:
            check(digest(target.read(name+'.gz'))==target.state['archives'][name]['compressed_sha256'],
                  'relocated archive mismatch')
        return dict(store=target.state['id'],destination=str(dest),files=len(sizes),original='retained')


def comparison_capabilities(capabilities, request, verified):
    """Partition registered producers by applicability under the checked case conditions."""
    applicable, unresolved = [], []
    for row in capabilities:
        if row['operation']!=request['purpose'] or request['output'] not in row['outputs']:
            continue
        if not set(row['inputs']).issubset(request['inputs']):
            unresolved.append(row)
            continue
        observed=verified.get('constraints',{})
        if any(key in observed and observed[key]!=value for key,value in row['constraints'].items()):
            continue
        evidence=verified.get('evidence',{})
        prerequisites=verified.get('prerequisites',{})
        ready=(all(observed.get(key)==value for key,value in row['constraints'].items())
               and all(evidence.get(key) for key in row['evidence'])
               and all(prerequisites.get(key)=='PASS' for key in row['prerequisites']))
        (applicable if ready else unresolved).append(row)
    return applicable, unresolved


def candidate_proposal(store, ref, entry, original_sha):
    """Compare explicit applicability evidence from one independently committed case."""
    refs=entry.get('refs')
    request=refs.get('i8') if isinstance(refs,dict) else None
    proposal=dict(id=digest(encode([store.state['id'],ref,original_sha])),
                  original=dict(ref=ref,sha256=original_sha),scope=entry.get('scope'),
                  status='BLOCKED',authority='NONE',expected=entry.get('expected_behavior'),
                  observed=entry.get('outcome'),first_failing_step=entry.get('first_failing_step'),
                  conditions=entry.get('conditions'),counterexample=entry.get('counterexample'))
    if entry.get('kind')!='failure':
        return dict(proposal,status='REJECTED',reason='the committed entry does not record a failure')
    if not isinstance(request,dict):
        return dict(proposal,reason='missing explicit applicability evidence',locator=ref+'#refs.i8')
    comparison=request.get('comparison')
    basis=('purpose','inputs','output','conditions')
    missing=[key for key in (*basis,'previous_revision') if not request.get(key)]
    if missing or not proposal['first_failing_step'] or not proposal['expected'] or proposal['observed'] is None:
        return dict(proposal,reason='missing failure or comparison inputs',missing=missing,
                    locator=ref+'#refs.i8')
    if request['conditions']!=entry.get('conditions'):
        return dict(proposal,reason='comparison condition differs from the failure condition',locator=ref+'#conditions')
    proposal.update(previous_revision=request['previous_revision'],comparison_basis={key:request[key] for key in basis},
                    input_pins=request['inputs'],source_pins=entry.get('sources'),
                    capability=request.get('capability'),method_revision=request.get('method_revision'),
                    recovery_evidence=request.get('recovery'))
    sources,versions=entry.get('sources'),entry.get('versions')
    has_sources=all(isinstance(values,list) and values and
                    all(isinstance(value,str) and value for value in values) for values in (sources,versions))
    reason=request.get('failure_kind')
    if reason=='missing-fact' or not has_sources:
        return dict(proposal,action='knowledge-lookup',reason='required fact or source pin is missing',
                    locator=ref+'#sources')
    if not isinstance(request['inputs'],dict) or not all(request['inputs'].values()):
        return dict(proposal,reason='missing named input pins',locator=ref+'#refs.i8.inputs')
    if not isinstance(comparison,dict) or not re.fullmatch(r'[1-9]\d*:[1-9]\d*',str(comparison.get('ref'))):
        return dict(proposal,reason='missing reproducible committed case pin',locator=ref+'#refs.i8.comparison')
    case_ref=comparison['ref']
    if case_ref==ref:
        return dict(proposal,reason='comparison must name an independent case',locator=case_ref)
    try:
        observed=candidate(store,case_ref,include_proposal=False)
    except (OSError,ValueError,KeyError,TypeError,IndexError,EOFError) as error:
        return dict(proposal,reason=str(error),locator=case_ref)
    case=observed.get('entry',{})
    case_refs=case.get('refs')
    verified=case_refs.get('i8') if isinstance(case_refs,dict) else None
    if (case.get('kind')!='test' or not isinstance(verified,dict)
            or observed.get('original_sha256')!=comparison.get('sha256')
            or verified.get('status')!='PASS' or case.get('conditions')!=request['conditions']
            or verified.get('method_revision')!=request.get('method_revision')
            or any(request[key]!=verified.get(key) for key in basis)):
        return dict(proposal,reason='comparison is stale, incomplete or inapplicable',locator=case_ref)
    proposal['comparison']=comparison
    artifact=dict(case_ref=case_ref,case_sha256=observed['original_sha256'],
                  observed=case.get('outcome'),comparison=verified)
    artifact_sha=digest(encode(artifact))
    checked=[result for result in observed['results'] if result['disposition']=='accepted'
             and result['status']=='closed' and result['test_ref']==comparison.get('test_ref')
             and result['outcome']==case.get('outcome')
             and any(file.get('state')=='verified' and file.get('sha256')==artifact_sha
                     for file in (result.get('evidence_check') or {}).get('files',[]))]
    if not comparison.get('test_ref') or case.get('outcome') is None or not checked:
        return dict(proposal,reason='no accepted test result verified the comparison artifact',
                    locator=case_ref+'#results',required_artifact_sha256=artifact_sha)
    if verified.get('conflict'):
        return dict(proposal,reason='comparison records conflicting evidence',locator=case_ref)
    resolution=source_resolution(dict(entry,ref=ref),store.state.get('kb'))
    if resolution['state']!='resolved' or resolution['versions_without_source']:
        return dict(proposal,action='knowledge-lookup',
                    reason=resolution.get('reason','source editions lack cited statements'),
                    locator=ref+'#sources',source_resolution=resolution)
    registry=Path(__file__).resolve().parents[2]/'contracts'/'capabilities.json'
    try:
        data=registry.read_bytes()
        check(digest(data)==verified.get('registry_sha256'),'capability registry pin changed or missing')
        capabilities=json.loads(data)['capabilities']
        check(all(isinstance(verified.get(key,{}),dict) for key in ('constraints','evidence','prerequisites')),
              'invalid capability applicability evidence')
        matching, unresolved=comparison_capabilities(capabilities,request,verified)
    except (OSError,ValueError,TypeError,KeyError) as error:
        return dict(proposal,reason=str(error),locator=case_ref+'#refs.i8')
    action=None
    if any(
            row['id']==request.get('capability') and row.get('revision')==verified.get('capability_revision')
            for row in matching) and all(
            request.get(key) and request[key]==verified.get(key) for key in ('capability','method_revision')):
        action={'missing-invocation':'verified-procedure','misrouted-invocation':'verified-procedure',
                'routing':'routing-repair','prerequisite':'prerequisite-repair',
                'parameter':'parameter-repair'}.get(reason)
    elif not matching and not unresolved:
        fields=('function','path','entry_point','inputs','outputs','tests','invalidation_keys')
        code=request.get('code')
        if not isinstance(code,dict) or any(not code.get(key) for key in fields):
            return dict(proposal,reason='code candidate specification is incomplete',locator=ref+'#refs.i8.code')
        proposal['code']={key:code[key] for key in fields}
        action='code-candidate'
    if not action:
        return dict(proposal,reason='no action follows from the verified comparison',locator=case_ref)
    return dict(proposal,status='DRAFT',action=action,reason=reason,
                test_receipt=dict(ref=case_ref,test_ref=comparison['test_ref'],artifact_sha256=artifact_sha),
                review='exact-diff and privacy review' if entry.get('scope')=='COMMON' else 'owner review')


def candidate(store,ref,*,include_proposal=True):
    """Read one committed entry and its recorded results. Write nothing and recover nothing."""
    n,j=map(int,ref.split(':'))
    check(n>=1 and j>=1,'invalid reference')
    state=store.state
    name=seg(n)
    c=state['cursors'].get(name)
    if not c or j>c['count']:
        intent=state.get('intent') or {}
        pending=intent.get('kind')=='append' and (intent['number'],intent['ordinal'])==(n,j)
        found=dict(ref=ref,state='pending' if pending else 'missing',absent=['entry' if c else 'segment'])
        archive=state.get('pending_archive')
        if pending:
            found.update(status='BLOCKED',pending=dict(kind='append',ref=ref),
                         recovery=dict(action='close',writer_step='recover'))
        elif intent.get('kind')=='close' and intent.get('number')==n:
            found.update(status='BLOCKED',pending=dict(kind='close',ref=ref),
                         recovery=dict(action='close',writer_step='recover'))
        elif archive and archive['name']==name:
            found.update(status='BLOCKED',pending=archive,
                         recovery=dict(action='compress',segment=n))
        elif state.get('batch_boundary') and n==state['active']+1:
            found.update(status='BLOCKED',pending=dict(kind='batch_boundary',ref=ref),
                         recovery=dict(action='compress-closed',writer_step='finish_boundary'))
        return found
    diagnostics=[]
    lines=store.committed(n,diagnostics)
    check(lines is not None, f'damaged segment {name}: {diagnostics}')
    entry=store.blob(json.loads(lines[j-1]))
    batch=next((dict(id=k,state=job['state']) for k,job in state['jobs'].items() if n in job['segments']),None)
    # A later batch can record a disposition for an earlier entry, so read each batch.
    results=[dict(batch=k,disposition=r['dispositions'][ref],
                  evidence_check=r.get('evidence_check'),**{f:r[f] for f in ('status','owner','outcome','test_ref')})
             for k,job in sorted(state['jobs'].items(),key=lambda item:int(item[0]))
             for r in job.get('history',[]) if ref in r.get('dispositions',{})]
    absent=[k for k in ('candidate','conditions','refs','sources','versions','replay_tests','repair',*CANDIDATE_TEXT)
            if not entry.get(k)]
    if not results:
        absent.append('result')
    original_sha=digest(encode(entry))
    found=dict(ref=ref,state='recorded',entry=entry,batch=batch,results=results,absent=absent,
               original_sha256=original_sha,**(dict(diagnostics=diagnostics) if diagnostics else {}))
    if include_proposal:
        found['proposal']=candidate_proposal(store,ref,entry,original_sha)
    if include_proposal and entry.get('candidate')=='knowledge':
        found['resolution']=source_resolution(dict(entry,ref=ref),state.get('kb'))
    return found


def candidates_for_event(store,event_id):
    """Read all committed entries with this exact event ID and account for unreadable ranges."""
    check(event_id.strip(),'expected a nonempty event ID')
    pointer=None
    diagnostics=[]
    matches=[]
    for segment in range(1,store.state['active']+1):
        for ref,entry in store.after(pointer,last=segment,diagnostics=diagnostics):
            if entry.get('event_id')==event_id:
                matches.append(dict(ref=ref,entry=entry,original_sha256=digest(encode(entry))))
        pointer=store.end(segment)
    state='recorded' if matches else 'missing'
    if any(row['state']=='pending' for row in diagnostics):
        state='partial'
    return dict(event_id=event_id,state=state,matches=matches,diagnostics=diagnostics)


def reader_name(name):
    check(re.fullmatch(r'[a-z][a-z-]*',name),'a reader name holds lower-case letters and hyphens')


def action(store,args):
    op=args.action
    state=store.state
    if op=='status':
        sizes=store.inspect()
        blocked=[name+'.gz: missing or unexpected size' for name,seal in state['archives'].items()
                 if sizes.get(name+'.gz')!=seal['compressed_bytes']]
        return dict(settings=state,files=sizes,used=sum(sizes.values()),available=store.free(),blocked_by=blocked,
                    protected=store.protected(),pending=state.get('intent') or state.get('pending_archive'),
                    leftovers=store.leftovers(sizes),readers=store.readers())
    if op=='configure':
        update_limits(state,args)
        store.save()
        return dict(budget=state['budget'],reserve=state['reserve'],
                    **{k:state[k] for k in ('compact_after',) if k in state})
    store.inspect()
    if op=='pointers':
        return store.readers()
    if op=='groups':
        return groups_reply(store,args.state,args.after,args.limit,args.near_after)
    if op=='read':
        reader_name(args.reader)
        pointer=store.pointer(args.reader)
        entries=[dict(row,ref=ref) for ref,row in store.after(pointer,args.limit)]
        return dict(entries=entries,waiting=store.waiting(pointer),next=entries[-1]['ref'] if entries else None)
    store.recover()
    if op=='advance':
        reader_name(args.reader)
        check(args.reader!='compaction','only compact moves the pointer compaction')
        target=position(args.ref)
        c=state['cursors'].get(seg(target[0]))
        check(target[0] and c and target[1]<=c['count'],'unknown entry '+args.ref)
        check(args.back or target>=position(store.pointer(args.reader)),
              'the pointer stands after '+args.ref+'; --back moves it to an earlier entry')
        store.move(args.reader,args.ref)
        store.save()
        return dict(reader=args.reader,**store.readers()['readers'][args.reader])
    if op=='compress-closed':
        return compress_closed(store)
    if state.get('pending_archive'):
        check(op=='compress' and seg(args.segment)==state['pending_archive']['name'],'a compression is pending')
        return store.finish_compress(args.segment)
    store.finish_boundary()
    if op=='append':
        return store.append(json.load(sys.stdin),tokenizer(state['reader']))
    if op=='close':
        return dict(active=store.new_segment())
    if op=='compress':
        return store.compress(args.segment)
    if op=='original':
        n,j=map(int,args.ref.split(':'))
        check(j>=1,'invalid ordinal')
        check(1<=n<=state['active'],'unknown segment')
        lines=store.committed(n)
        check(j<=len(lines),'unknown reference')
        return store.blob(json.loads(lines[j-1]))
    if op=='index':
        records=[]
        for i in range(1,state['active']+1):
            records.extend(records_for(store,i))
        store.put('index.json',encode(dict(store=state['id'],groups=merge(records))))
        return dict(path='index.json',entries=len(records))
    if op in ('hold','release'):
        n=args.segment
        check(1<=n<=state['active'],'unknown segment')
        ids=state['holds'].setdefault(str(n),[])
        check(args.investigation.strip(),'empty investigation')
        if op=='hold' and args.investigation not in ids:
            ids.append(args.investigation)
        if op=='release':
            check(args.investigation in ids,'unknown investigation')
            ids.remove(args.investigation)
            if not ids:
                del state['holds'][str(n)]
        store.save()
        return state['holds']
    if op=='register-copy':
        raw=store.segment(args.segment)
        check(seg(args.segment) in state['archives'],'verified archived segment required')
        name='disposable-'+secrets.token_hex(10)+'.jsonl'
        state['copies'][name]=args.segment
        store.room(len(raw)+len(encode(state))*2)
        store.put(name,raw)
        store.save()
        return dict(path=name,backup=seg(args.segment)+'.gz')
    if op=='improvement-start':
        job=state['jobs'][args.batch]
        data=store.read('handoff-'+args.batch+'.json')
        check(digest(data)==job['handoff'],'changed handoff')
        return json.loads(data)
    if op=='result':
        job=state['jobs'][args.batch]
        result=json.load(sys.stdin)
        check(job['state']=='success' and result['handoff']==job['handoff'] and
              all(isinstance(result.get(k),str) and result[k].strip() for k in ('owner','outcome','test_ref')),
              'completed handoff and pinned improvement result required')
        check(result.get('status') in ('not fixed','open','failure','closed'),'explicit improvement status required')
        data=store.read('handoff-'+args.batch+'.json')
        check(digest(data)==job['handoff'],'changed handoff')
        work=json.loads(data)
        candidates={r['ref'] for k in ('knowledge_candidates','skill_candidates') for r in work[k]}
        dispositions=result.get('dispositions',{})
        check(isinstance(dispositions,dict) and set(dispositions)==candidates,'one disposition per candidate required')
        check(all(d in ('pending','not confirmed','open','accepted','rejected') for d in dispositions.values()),'invalid disposition')
        if result['status']=='closed':
            check(all(d in ('accepted','rejected') for d in dispositions.values()),'unresolved candidate')
            for row in work['knowledge_candidates']:
                # A stored handoff of an earlier version names the same state 'verified'.
                check(dispositions[row['ref']]!='accepted' or row['resolution']['state'] in ('resolved','verified'),
                      'knowledge pin unresolved')
        result.pop('evidence_check',None)
        if 'evidence' in result:
            result['evidence_check']=evidence_check(result['evidence'])
        previous=job.get('improvement')
        check(not previous or previous['status']!='closed' or same_closed_result(previous,result),'conflicting closed result')
        def content(row):
            return dict(row,evidence_check=(row.get('evidence_check') or {}).get('files'))
        if previous and content(previous)==content(result):
            result=previous
        else:
            job.setdefault('history',[]).append(result)
        job['improvement']=result
        store.save()
        return dict(result,text=evidence_text(result))
    if op=='preview':
        p=store.preview()
        return dict(plan=p,forecast=dict(reclaimable_logical_bytes=p['bytes'],
                    reclaimable_allocated_bytes=p['allocated_bytes'],
                    budget_shortfall_after_cleanup=max(0,sum(p['files'].values())-p['bytes']-state['budget'])
                        if state['budget'] is not None else 0,
                    reserve_shortfall_after_cleanup=max(0,state['reserve']-store.free()-p['allocated_bytes'])))
    if op=='apply':
        return store.apply(json.load(sys.stdin)['plan'])
    if op=='relocate':
        return relocate(store,args.destination,args.approve_destination)
    reviewed=store.extract(json.load(sys.stdin))
    if op=='extract':
        return reviewed
    # Output only the independently reviewed bytes and a generic handoff.
    with io.BytesIO() as buf:
        with zipfile.ZipFile(buf,'w') as bundle:
            bundle.writestr(zipfile.ZipInfo('finding.txt'),reviewed['text'])
            bundle.writestr(zipfile.ZipInfo('handoff.txt'),'COMMON finding. Obtain explicit user approval before PR or MR submission.\n')
        data=buf.getvalue()
    import base64
    return dict(filename='common-finding.zip',sha256=digest(data),base64=base64.b64encode(data).decode(),
                **{key:reviewed[key] for key in ('privacy',) if key in reviewed})


def count(value):
    if value=='all':
        return None
    number=int(value) if value.isdecimal() else 0
    if number<1:
        raise argparse.ArgumentTypeError('expected a positive number or all')
    return number


def create(root,config,kb=None,limits=None):
    """Create a new log in a new folder and return its state."""
    tokenizer(config)
    with directory(root,True) as fd:
        store=Store(fd)
        store.state=dict(format=2,id=secrets.token_hex(16),active=1,budget=None,compact_after=COMPACT_AFTER,
            reader=config,cursors={},archives={},copies={},holds={},objects={},order=[],indexes={},jobs={})
        if kb:
            store.state['kb']=kb
        update_limits(store.state,limits or argparse.Namespace(budget=None,reserve=1_000_000_000))
        store.room(len(encode(store.state))+512)
        store.put(seg(1),b'')
        store.state['cursors'][seg(1)]=cursor(store.info(seg(1)))
        store.save()
        return store.state


def record_refusal(error):
    """Write one event of the refusal into the event file. The project log gets no entry, so no refusal follows from it."""
    package=Path(__file__).resolve().parents[2]
    if not (package/'harness/checks.py').is_file():       # the skill also works without the other parts of the package
        return
    sys.path.append(str(package))
    try:
        from harness.checks import record_stop
        record_stop(error)
    except Exception as fault:
        print(f'WARNING: the refusal left no event: {type(fault).__name__}: {fault}',file=sys.stderr)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    subs=p.add_subparsers(dest='action',required=True)
    for op in ('init','configure'):
        sub=subs.add_parser(op)
        sub.add_argument('--budget',type=int)
        sub.add_argument('--reserve',type=int,default=1_000_000_000 if op=='init' else None)
        sub.add_argument('--compact-after',type=int,metavar='N',
                         help='waiting entries that start a compaction after an append; 0 starts none')
        if op=='init':
            sub.add_argument('--reader',type=Path)
            sub.add_argument('--kb',type=Path)
            sub.add_argument('--kb-sha256')
    for op in ('close','status','append','index','preview','apply','extract','common-zip'):
        subs.add_parser(op)
    subs.add_parser('compact',help='join duplicates, group equal causes and count them; compress nothing')
    subs.add_parser('compress-closed',help='write gzip files of the closed segments that the compaction has read')
    subs.add_parser('pointers',help='show the pointer and the waiting entries of each reader')
    sub=subs.add_parser('groups',help='show each cause with its count, dates, defects and references')
    sub.add_argument('--state')
    sub.add_argument('--after',type=int,default=0,metavar='N')
    sub.add_argument('--near-after',type=int,default=0,metavar='N',help='first row of the similar groups')
    sub.add_argument('--limit',type=count,default=PAGE,metavar='N|all')
    sub=subs.add_parser('read',help='show the entries after the pointer of one reader; move no pointer')
    sub.add_argument('reader')
    sub.add_argument('--limit',type=count,default=PAGE,metavar='N|all')
    sub=subs.add_parser('advance',help='store the pointer of one reader after its work')
    sub.add_argument('reader')
    sub.add_argument('ref')
    sub.add_argument('--back',action='store_true')
    subs.add_parser('original').add_argument('ref')
    sub=subs.add_parser('candidate',help='read committed evidence without writing')
    sub.add_argument('ref',nargs='?')
    sub.add_argument('--event-id',help='find each committed entry with this exact event ID')
    for op in ('worker','improvement-start','result'):
        subs.add_parser(op).add_argument('batch')
    for op in ('compress','register-copy','hold','release'):
        sub=subs.add_parser(op)
        sub.add_argument('segment',type=int)
        if op in ('hold','release'):
            sub.add_argument('investigation')
    sub=subs.add_parser('relocate')
    sub.add_argument('destination',type=Path)
    sub.add_argument('--approve-destination',required=True)
    args=p.parse_args()
    if args.action=='candidate':
        try:
            check((args.ref is None)!=(args.event_id is None),'give one entry reference or --event-id')
            with directory(args.root,shared=True) as fd:
                store=load(fd)
                if args.event_id is not None:
                    return candidates_for_event(store,args.event_id)
                return candidate(store,args.ref)
        except (OSError,ValueError,KeyError,TypeError,IndexError,EOFError,zlib.error) as error:
            print(json.dumps(dict(error=str(error))),file=sys.stderr,flush=True)
            raise SystemExit(2) from error
    if args.action=='worker':
        return worker(args.root,args.batch)
    if args.action=='compact':
        return compact(args.root)
    if args.action=='init':
        kb=None
        config=json.loads(args.reader.read_bytes()) if args.reader else dict(PLAIN_READER)
        if args.kb or args.kb_sha256:
            check(args.kb and args.kb_sha256,'both --kb and --kb-sha256 required')
            package=str(Path(__file__).resolve().parents[2]/'kb')
            if Path(package,'collection_store.py').is_file():       # the skill also works without the other parts of the package
                sys.path.append(package)
            with args.kb.open('rb') as stream:
                check(hashlib.file_digest(stream,'sha256').hexdigest()==args.kb_sha256,'wrong knowledge snapshot digest')
            kb=dict(path=str(args.kb.resolve()),sha256=args.kb_sha256)
        return create(args.root,config,kb,args)
    queue=[]
    start=False
    with directory(args.root) as fd:
        store=load(fd)
        result=action(store,args)
        if args.action=='append':
            start=compaction_due(store)
        if args.action in ('compress','compress-closed'):
            store.finish_boundary()
            queue=[key for key,job in store.state['jobs'].items() if job['state']=='pending']
    if start:
        result=dict(result,compaction=dispatch(args.root,'compact'))
    if queue:
        result=dict(result,dispatch={k:dispatch(args.root,'worker',k) for k in queue})
    return result


if __name__=='__main__':
    os.umask(0o077)
    signal.signal(signal.SIGIO, signal.SIG_IGN)
    try:
        print(json.dumps(main(),sort_keys=True))
    except (OSError,ValueError,KeyError,TypeError,IndexError,EOFError) as error:
        print(json.dumps(dict(error=str(error))),file=sys.stderr,flush=True)
        record_refusal(error)
        sys.exit(2)
