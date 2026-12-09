#!/bin/bash
# Iteration 3 build of the candidate database WORK_DIR/work/build.sqlite3. See kb/ontology-creation/BUILD.md.
set -e
: "${SOURCE_DIR:?set SOURCE_DIR to the folder of the source files (kb/ontology-creation/BUILD.md)}"
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
S=${WORK_DIR:-$REPO/tmp/build-it3}; R=$REPO/kb/ontology.py
export SOURCE_DIR WORK_DIR=$S
AS_OF=$(python3 -B -c 'import sys; sys.path.insert(0, sys.argv[1]); from paths import AS_OF; print(AS_OF)' "$HERE/..")
export AS_OF
cd "$S"
cp work/cand.sqlite3 work/build.sqlite3
python3 -B $R --db work/build.sqlite3 load work/fix_it3.json >/dev/null
python3 -B $R --db work/build.sqlite3 withdraw work/withdraw_it3.json >/dev/null
python3 -B $R --db work/build.sqlite3 load work/rec_it3.json >/dev/null
python3 -B $R --db work/build.sqlite3 withdraw work/withdraw2_it3.json >/dev/null
python3 "$HERE/find.py"
python3 -B $R --db work/build.sqlite3 load work/occ_it3.json >/dev/null
for f in work/extra_*.json; do [ -f "$f" ] && python3 -B $R --db work/build.sqlite3 load $f >/dev/null; done
python3 -B $R --db work/build.sqlite3 load-owl2rl --valid-from 2026-12-07 >/dev/null
python3 -B $R --db work/build.sqlite3 reason --as-of "$AS_OF"
