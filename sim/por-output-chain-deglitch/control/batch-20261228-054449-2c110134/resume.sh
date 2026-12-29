#!/bin/bash
# Issue #324: resume.py after run.sh's Part A ended in DecksFailed (capacity).
RUN=$(dirname "$(readlink -f "$0")")
cd "$RUN/../../../.." || exit 97
export PYTHONUNBUFFERED=1
date -u +%Y-%m-%dT%H:%M:%SZ > "$RUN/resume.started"
python3 "$RUN/resume.py" "$@"
echo $? > "$RUN/resume.rc"
date -u +%Y-%m-%dT%H:%M:%SZ > "$RUN/resume.ended"
