"""Private project log with verified closed segments. POSIX, Python standard library."""
import argparse
import contextlib
import datetime
import fcntl
import gzip
import hashlib
import json
import io
import subprocess
import zlib
import zipfile
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import stat
import sys


def encode(value):
    return (json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False) + '\n').encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def check(test, message):
    if not test:
        raise ValueError(message)


def seg(number):
    return f'segment-{number:08d}.jsonl'


# Names that a write creates before the state records them. A process stop between the two leaves the file.
STAGED=re.compile(r'\.pending-[0-9a-f]{24}|disposable-[0-9a-f]{20}\.jsonl')
PAYLOAD=re.compile(r'payload-([0-9a-f]{64})\.json')


def update_limits(state, args):
    for key in ('budget', 'reserve'):
        value = getattr(args, key)
        if value is not None:
            check(value >= (0 if key == 'reserve' else 1), f'invalid {key}')
            state[key] = value


@contextlib.contextmanager
def directory(path, create=False):
    # Walk anchored FDs. Never follow a symlink, including in a parent component.
    path = Path(path)
    check('..' not in path.parts, 'parent traversal')
    path = path.absolute()
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open('/', flags)
    try:
        for i, part in enumerate(path.parts[1:], 1):
            if create and i == len(path.parts) - 1:
                os.mkdir(part, mode=0o700, dir_fd=fd)
                os.fsync(fd)
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        check(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
              'log store must be private and owned by this user')
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


class Store:
    def __init__(self, fd):
        self.fd = fd
        self.state = {}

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

    @contextlib.contextmanager
    def locked(self, name, optional=False):
        st = self.info(name)
        fd = os.open(name, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        try:
            check(os.path.samestat(st, os.fstat(fd)), 'changed target: '+name)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                check(hasattr(fcntl, 'F_SETLEASE'), 'cleanup requires Linux file leases')
                fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_WRLCK)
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
            if STAGED.fullmatch(name) or payload and payload[1] == digest(self.read(name)):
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
        for job in st['jobs']:
            known.update(('work-'+job+'.lock','handoff-'+job+'.json'))
        if st.get('intent'):
            intent = st['intent']
            known.add(seg(intent['number']))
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

    def append(self, event, reader):
        validate_event(event)
        key=event.get('event_id')
        previous=self.state.get('last_event',{})
        if key and key==previous.get('id'):
            check(previous['sha256']==digest(encode(event)),'retry event differs')
            return previous['receipt']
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
        self.state['intent']=intent
        # Payloads are durable before the intent can refer to them. A payload of a stopped
        # append stays in the store, and status lists it under leftovers.
        self.room(len(data)+(len(original) if original else 0)+len(encode(self.state))*3+4096)
        if original is not None:
            self.put(object_name,original)
            self.state['objects'][object_name]=len(original)
        self.save()
        self.finish_append(False)
        return dict(ref=f'{n}:{ordinal}',active=name,tokens=tokens,payload=object_name)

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
        del self.state['intent']
        self.save()

    def recover(self):
        intent=self.state.get('intent')
        if intent:
            if intent['kind']=='close':
                self.finish_close()
            elif intent['kind']=='append':
                self.finish_append(True)
            else:
                raise ValueError('unsupported recovery intent')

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

    def preview(self):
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
            elif not job or job['state']!='success' or not job['improvement'] or job['improvement']['status']!='closed':
                reason='unresolved compaction or improvement'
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
            if not reason:
                with self.locked(name,optional=True) as lock:
                    if lock is None:
                        reason='in use'
            if reason:
                blocked.append(dict(path=name,reason=reason))
                continue
            st=self.info(name)
            items.append(dict(path=name,bytes=st.st_size,allocated_bytes=st.st_blocks*512,
                              inode=st.st_ino,mtime_ns=st.st_mtime_ns,sha256=seal['sha256'],backup=seg(n)+'.gz'))
        return dict(store=state['id'],state_sha256=digest(self.read('state.json')),
                    files=sizes,items=items,blocked=blocked,protected=self.protected(),
                    bytes=sum(i['bytes'] for i in items),allocated_bytes=sum(i['allocated_bytes'] for i in items))

    def apply(self, plan):
        check(plan == self.preview(), 'stale or edited cleanup plan')
        with contextlib.ExitStack() as stack:
            handles = [(i,stack.enter_context(self.locked(i['path']))) for i in plan['items']]
            for i,fd in handles:
                name = i['path']
                check(os.path.samestat(self.info(name),os.fstat(fd)) and
                      digest(os.pread(fd, i['bytes'], 0)) == i['sha256'], 'changed cleanup target')
                check(digest(self.read(i['backup'])) == self.state['archives'][i['backup'][:-3]]['compressed_sha256'],
                      'backup no longer matches')
            for i,fd in handles:
                check(os.path.samestat(self.info(i['path']), os.fstat(fd)), 'target replaced')
                os.unlink(i['path'],dir_fd=self.fd)
            os.fsync(self.fd)
        return dict(removed=[i['path'] for i in plan['items']],bytes=plan['bytes'])

    def extract(self, review):
        check(set(review)=={'ref','text','reviewer','sha256','store'}, 'invalid review')
        check(review['store']==self.state['id'], 'wrong store')
        i,j = map(int,review['ref'].split(':'))
        check(j>=1 and str(i) not in self.state['holds'], 'invalid or held reference')
        rows=self.segment(i).splitlines()
        check(j<=len(rows),'unknown reference')
        row=self.blob(json.loads(rows[j-1]))
        check(row['scope']=='COMMON' and row['kind']=='finding','only COMMON findings')
        check(review['reviewer'].strip() and review['reviewer'] != row['author'],'separate review required')
        text=review['text']
        check(text.strip() and text in row['text'] and digest(text.encode())==review['sha256'],
              'unapproved or changed extract')
        return dict(classification='COMMON',text=text,sha256=review['sha256'])



EMPTY=digest(b'')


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


def validate_event(row,dated=False):
    check(isinstance(row,dict),'expected an event object')
    row.setdefault('scope','PROJECT')
    required=('author','text')
    for name in required:
        check(isinstance(row.get(name),str) and row[name].strip(),'missing '+name)
    check(row['kind'] in ('decision','failure','test','finding','interaction','correction','conflict'),'bad kind')
    check(row['scope'] in ('PROJECT','LOCAL','COMMON'),'invalid scope')
    allowed={'event_id','author','text','kind','scope','case','project','component','subject','conditions','units',
             'versions','outcome','signal','refs','repair','original_needed','candidate','replay_tests','sources',*CANDIDATE_TEXT}
    if dated:
        allowed.add('date')
    check(not set(row)-allowed,'unrecognized event fields')
    for key in ('event_id','case','project','component','subject','repair','candidate'):
        if key in row:
            check(isinstance(row[key],str) and row[key].strip(),'invalid '+key)
    for key in CANDIDATE_TEXT:
        if key in row:
            check(isinstance(row[key],str) and row[key].strip() and len(row[key])<=CANDIDATE_TEXT_LIMIT,'invalid '+key)
    if row['kind']=='interaction':
        check(row.get('signal') in ('correction','repetition','insistence','confusion','unreadability','frustration'),
              'explicit user signal required')
        refs=row.get('refs',{})
        check(isinstance(refs,dict) and isinstance(refs.get('request'),str) and refs['request'].strip()
              and not set(refs)-{'request','action','correction','result'},'request and typed refs required')
        check(row.get('repair') in ('confirmed','unconfirmed','open'),'missing repair state')
        if row['repair']=='confirmed':
            check(bool(refs.get('result')),'confirmation needs a result reference')
    if row.get('candidate')=='skill':
        check(bool(row.get('replay_tests')),'skill candidate needs replay tests')
    if row.get('candidate')=='knowledge':
        check(all(isinstance(row.get(k),list) and row[k] and all(isinstance(x,str) and x for x in row[k])
                  for k in ('sources','versions')),'knowledge candidate needs source/version')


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
    signals={}
    for row in records:
        if row.get('signal'):
            item=signals.setdefault(row['signal'],dict(count=0,confirmed=0,unconfirmed=0,open=0,refs=[]))
            item['count']+=1
            item[row['repair']]+=1
            item['refs'].append(row['ref'])
    return dict(classification='PROJECT',store=store.state['id'],new=merge(records),prior=merge(prior),
                reader_accounting=store.state['reader'],sources_and_versions=[
                    dict(ref=r['ref'],sources=r.get('sources'),versions=r['versions'])
                    for r in all_rows if r.get('versions')],
                prior_decisions_tests=[r for r in prior if r['kind'] in ('test','decision')],
                originals_needed=[r['ref'] for r in all_rows if r.get('original_needed')],
                skill_candidates=[r for r in all_rows if r.get('candidate')=='skill'],
                knowledge_candidates=[dict(r,resolution=source_resolution(r,store.state.get('kb')))
                                      for r in all_rows if r.get('candidate')=='knowledge'],
                signals=signals,receipts=receipts,archive_count=len(receipts),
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


def dispatch(root,key):
    try:
        subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),str(root),'worker',key],
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            close_fds=True,start_new_session=True)
        return 'started'
    except OSError as exc:
        return 'pending: '+str(exc)


def relocate(store,dest,approval):
    check(dest.is_absolute() and str(dest)==approval and '..' not in dest.parts,'exact absolute approved destination required')
    check(not any(j['state']=='processing' for j in store.state['jobs'].values()),'active compaction')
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


def candidate(store,ref):
    """Read one committed entry and its recorded results. Write nothing and recover nothing."""
    n,j=map(int,ref.split(':'))
    check(n>=1 and j>=1,'invalid reference')
    state=store.state
    name=seg(n)
    c=state['cursors'].get(name)
    if not c or j>c['count']:
        intent=state.get('intent') or {}
        pending=intent.get('kind')=='append' and (intent['number'],intent['ordinal'])==(n,j)
        return dict(ref=ref,state='pending' if pending else 'missing',absent=['entry' if c else 'segment'])
    if name in os.listdir(store.fd):
        # Bytes after the cursor are not committed.
        lines=store.read(name)[:c['bytes']].splitlines(keepends=True)
        chain=EMPTY
        for line in lines:
            chain=extend(chain,line)
        check(len(lines)==c['count'] and chain==c['chain'],'original chain mismatch; retained')
    else:
        lines=store.segment(n).splitlines()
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
    found=dict(ref=ref,state='recorded',entry=entry,batch=batch,results=results,absent=absent)
    if entry.get('candidate')=='knowledge':
        found['resolution']=source_resolution(dict(entry,ref=ref),state.get('kb'))
    return found


def action(store,args):
    op=args.action
    state=store.state
    if op=='status':
        sizes=store.inspect()
        blocked=[name+'.gz: missing or unexpected size' for name,seal in state['archives'].items()
                 if sizes.get(name+'.gz')!=seal['compressed_bytes']]
        return dict(settings=state,files=sizes,used=sum(sizes.values()),available=store.free(),blocked_by=blocked,
                    protected=store.protected(),pending=state.get('intent') or state.get('pending_archive'),
                    leftovers=store.leftovers(sizes))
    if op=='configure':
        update_limits(state,args)
        store.save()
        return dict(budget=state['budget'],reserve=state['reserve'])
    store.inspect()
    if op=='candidate':
        return candidate(store,args.ref)
    store.recover()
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
        return store.blob(json.loads(store.segment(n).splitlines()[j-1]))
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
              'completed compaction and pinned improvement result required')
        check(result.get('status') in ('open','failure','closed'),'explicit improvement status required')
        data=store.read('handoff-'+args.batch+'.json')
        check(digest(data)==job['handoff'],'changed handoff')
        work=json.loads(data)
        candidates={r['ref'] for k in ('knowledge_candidates','skill_candidates') for r in work[k]}
        dispositions=result.get('dispositions',{})
        check(isinstance(dispositions,dict) and set(dispositions)==candidates,'one disposition per candidate required')
        check(all(d in ('pending','open','accepted','rejected') for d in dispositions.values()),'invalid disposition')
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
    return dict(filename='common-finding.zip',sha256=digest(data),base64=base64.b64encode(data).decode())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    subs=p.add_subparsers(dest='action',required=True)
    for op in ('init','configure'):
        sub=subs.add_parser(op)
        sub.add_argument('--budget',type=int)
        sub.add_argument('--reserve',type=int,default=1_000_000_000 if op=='init' else None)
        if op=='init':
            sub.add_argument('--reader',required=True,type=Path)
            sub.add_argument('--kb',type=Path)
            sub.add_argument('--kb-sha256')
    for op in ('close','status','append','index','preview','apply','extract','common-zip'):
        subs.add_parser(op)
    subs.add_parser('original').add_argument('ref')
    subs.add_parser('candidate',help='read one entry and its results; write nothing').add_argument('ref')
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
    if args.action=='worker':
        return worker(args.root,args.batch)
    if args.action=='init':
        config=json.loads(args.reader.read_bytes())
        tokenizer(config)
    queue=[]
    with directory(args.root,args.action=='init') as fd:
        if args.action=='init':
            store=Store(fd)
            store.state=dict(format=2,id=secrets.token_hex(16),active=1,budget=None,
                reader=config,cursors={},archives={},copies={},holds={},objects={},order=[],indexes={},jobs={})
            if args.kb or args.kb_sha256:
                check(args.kb and args.kb_sha256,'both --kb and --kb-sha256 required')
                with args.kb.open('rb') as stream:
                    check(hashlib.file_digest(stream,'sha256').hexdigest()==args.kb_sha256,'wrong knowledge snapshot digest')
                store.state['kb']=dict(path=str(args.kb.resolve()),sha256=args.kb_sha256)
            update_limits(store.state,args)
            store.room(len(encode(store.state))+512)
            store.put(seg(1),b'')
            store.state['cursors'][seg(1)]=cursor(store.info(seg(1)))
            store.save()
            return store.state
        store=load(fd)
        result=action(store,args)
        if args.action=='compress':
            store.finish_boundary()
            queue=[key for key,job in store.state['jobs'].items() if job['state']=='pending']
    if queue:
        result=dict(result,dispatch={k:dispatch(args.root,k) for k in queue})
    return result


if __name__=='__main__':
    os.umask(0o077)
    signal.signal(signal.SIGIO, signal.SIG_IGN)
    try:
        print(json.dumps(main(),sort_keys=True))
    except (OSError,ValueError,KeyError,TypeError,IndexError,EOFError) as error:
        print(json.dumps(dict(error=str(error))),file=sys.stderr)
        sys.exit(2)
