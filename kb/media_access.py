"""Open reference-only media paths beneath an explicit local root."""
import os
from pathlib import Path
from pathlib import PureWindowsPath
import stat
import re


def open_scoped_media(root,relative):
    """Return a regular-file descriptor and size without following path symlinks."""
    if not isinstance(relative,(str,os.PathLike)):
        raise ValueError('media path must be a nonempty relative POSIX path')
    raw=os.fspath(relative)
    if (not isinstance(raw,str) or not raw or '\\' in raw or raw.startswith('~')
            or Path(raw).is_absolute() or PureWindowsPath(raw).is_absolute() or PureWindowsPath(raw).drive):
        raise ValueError('media path must be a nonempty relative POSIX path')
    parts=Path(raw).parts
    if not parts or any(part in ('','.','..') for part in parts):
        raise ValueError('media path must be a nonempty relative path')
    flags=os.O_RDONLY|getattr(os,'O_CLOEXEC',0)|getattr(os,'O_NOFOLLOW',0)
    parent=os.open(root,os.O_RDONLY|getattr(os,'O_DIRECTORY',0)|getattr(os,'O_CLOEXEC',0)|getattr(os,'O_NOFOLLOW',0))
    try:
        for part in parts[:-1]:
            child=os.open(part,os.O_RDONLY|getattr(os,'O_DIRECTORY',0)|getattr(os,'O_NOFOLLOW',0),dir_fd=parent)
            os.close(parent);parent=child
        file=os.open(parts[-1],flags,dir_fd=parent)
        info=os.fstat(file)
        if not stat.S_ISREG(info.st_mode):
            os.close(file)
            raise ValueError('media reference does not identify a regular file')
        return file,info.st_size
    finally:
        os.close(parent)


def byte_range(size,header=None):
    """Return a single HTTP byte range as status, start, end and Content-Range value."""
    if type(size) is not int or size<0:
        raise ValueError('file size must be a nonnegative integer')
    start,end=0,size-1
    if not header:
        return 200,start,end,None
    match=re.fullmatch(r'bytes=(\d*)-(\d*)',header.strip())
    if not match or size==0:
        raise ValueError('invalid byte range')
    left,right=match.groups()
    if left:
        start=int(left);end=int(right) if right else size-1
    elif right:
        suffix=int(right);start=max(0,size-suffix);end=size-1
    end=min(end,size-1)          # RFC 9110: the server cuts the end of a range to the file
    if start>end:
        raise ValueError('invalid byte range')
    return 206,start,end,f'bytes {start}-{end}/{size}'
