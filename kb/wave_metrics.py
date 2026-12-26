"""Summarize resource measurements from GNU time files."""

import math
from pathlib import Path
import re
import stat


NUMBER = r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?"
SAMPLE = re.compile(
    rf"elapsed_s=({NUMBER})\s+cpu_user_s=({NUMBER})\s+cpu_sys_s=({NUMBER})"
    r"\s+max_rss_kib=([0-9]+)\s+exit=([0-9]+)"
)
DIAGNOSTIC = re.compile(r"Command exited with non-zero status ([1-9][0-9]*)")


def _samples(path):
    pending_status = None
    samples = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        diagnostic = DIAGNOSTIC.fullmatch(line)
        if diagnostic and pending_status is None:
            pending_status = int(diagnostic[1])
            continue
        match = SAMPLE.fullmatch(line)
        if not match:
            raise ValueError(f"{path}:{number}: invalid timing record")
        elapsed, user, system = map(float, match.groups()[:3])
        rss, status = map(int, match.groups()[3:])
        if not all(map(math.isfinite, (elapsed, user, system))):
            raise ValueError(f"{path}:{number}: nonfinite timing value")
        if status > 255 or (pending_status is not None and pending_status != status):
            raise ValueError(f"{path}:{number}: inconsistent exit status")
        samples.append((elapsed, user, system, rss, status))
        pending_status = None
    if pending_status is not None or not samples:
        raise ValueError(f"{path}: incomplete timing file")
    return samples


def summarize(paths):
    """Count distinct files and aggregate their timing samples, including failures.

    Missing files contribute to file coverage. Repeated paths, symlinks and
    hard links to the same file contribute once. Measured and failed count
    samples, including separate attempts appended to the same file. Resource
    values are null when no sample exists. Elapsed time sums recorded durations
    and can include overlapping commands.
    """
    seen_paths, seen_files = set(), set()
    samples = []
    files = missing = duplicates = 0
    for path in paths:
        path = Path(path).resolve()
        if path in seen_paths:
            duplicates += 1
            continue
        seen_paths.add(path)
        try:
            info = path.stat()
        except FileNotFoundError:
            files += 1
            missing += 1
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{path}: expected a regular timing file")
        identity = (info.st_dev, info.st_ino)
        if identity in seen_files:
            duplicates += 1
            continue
        seen_files.add(identity)
        files += 1
        samples.extend(_samples(path))
    try:
        elapsed = math.fsum(sample[0] for sample in samples) if samples else None
        cpu = math.fsum(value for sample in samples for value in sample[1:3]) if samples else None
    except OverflowError as error:
        raise ValueError("timing totals exceed the finite numeric range") from error
    return dict(
        files=files,
        measured=len(samples),
        failed=sum(sample[4] != 0 for sample in samples),
        elapsed_s=elapsed,
        cpu_s=cpu,
        max_rss_kib=max((sample[3] for sample in samples), default=None),
        missing=missing,
        duplicates=duplicates,
    )


def observed(values, *, peak=False):
    """Report a sum or maximum and its coverage, preserving unknown samples."""
    samples = [value for value in values if value is not None]
    if not samples:
        total = None
    elif peak:
        total = max(samples)
    elif all(type(value) is int for value in samples):
        total = sum(samples)
    else:
        try:
            total = math.fsum(samples)
        except OverflowError:
            total = None
    return dict(observed=total, measured=len(samples), expected=len(values),
                complete=bool(values) and len(samples) == len(values) and total is not None)


def union_seconds(intervals):
    """Measure covered wall time in one clock domain without counting overlaps."""
    if not intervals:
        return None
    ordered = sorted(intervals)
    start, end = ordered[0]
    spans = []
    for next_start, next_end in ordered[1:]:
        if next_start > end:
            spans.append(end - start)
            start, end = next_start, next_end
        else:
            end = max(end, next_end)
    spans.append(end - start)
    return observed(spans)["observed"]
