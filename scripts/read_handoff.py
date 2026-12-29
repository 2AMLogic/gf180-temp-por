"""Read an ignored local handoff or list eligible sibling handoff metadata."""

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path


INLINE_BYTES = 10 * 1024
MAX_HEADERS = 9
MAX_SIBLING_DIRS = 64
STALE_HOURS = 168
NOTE_PATH = Path(".claude/handoff.md")


def worktree_root(cwd=None):
    root = subprocess.check_output(
        ["git", "rev-parse", "--show-toplevel"], cwd=cwd, stderr=subprocess.DEVNULL
    )
    return Path(os.fsdecode(root[:-1]))


@contextmanager
def open_note(root):
    # check-ignore consults this worktree's index and excludes tracked files.
    subprocess.run(
        ["git", "check-ignore", "-q", "--", NOTE_PATH],
        cwd=root, check=True, stderr=subprocess.DEVNULL,
    )
    directory = os.open(
        root / NOTE_PATH.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )
    try:
        # Anchor lookup to the opened directory. O_NONBLOCK also lets us
        # reject a FIFO without waiting for another process to open it.
        fd = os.open(
            NOTE_PATH.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
    finally:
        os.close(directory)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected a regular file with a single link")
        with os.fdopen(fd, "rb", closefd=False) as note:
            yield note, info
    finally:
        os.close(fd)


def age_hours(info):
    return max(0, int((time.time() - info.st_mtime) / 3600))


def age_label(hours):
    if hours < 1:
        return "just now"
    if hours < 48:
        return f"{hours}h old"
    return f"{hours // 24}d old"


def list_siblings():
    configured_root = os.environ.get("REPO_HANDOFF_SIBLING_ROOT")
    if not configured_root:
        return
    try:
        current = worktree_root()
    except subprocess.CalledProcessError:
        current = Path.cwd()
    try:
        entries = list((current / configured_root).iterdir())
    except OSError:
        return
    # Non-recursive, alphabetical scan of visible directories. Links are skipped
    # without following them, and one uninspectable entry does not end the scan.
    directories = []
    for path in sorted(entries):
        if path.name.startswith("."):
            continue
        try:
            if stat.S_ISDIR(path.lstat().st_mode):
                directories.append(path)
        except OSError:
            continue

    lines = []
    for candidate in directories[:MAX_SIBLING_DIRS]:
        try:
            if (not (candidate / ".git").exists()
                    or not (candidate / NOTE_PATH).is_file()):
                continue
            root = worktree_root(candidate)
            if root == current or root != candidate.resolve():
                continue
            with open_note(root) as (_, info):
                hours = age_hours(info)
        except (OSError, ValueError, subprocess.CalledProcessError):
            continue
        label = age_label(hours)
        if hours >= STALE_HOURS:
            label += ", STALE - older than 7 days"
        path = json.dumps(os.fspath(root / NOTE_PATH))
        lines.append(f"  - {path} ({label})")

    if lines:
        print("\n".join(lines))
        if len(directories) > MAX_SIBLING_DIRS:
            print(f"  (scan stopped after {MAX_SIBLING_DIRS} directories)")


def claude_preview(note, info):
    if info.st_size <= INLINE_BYTES:
        body = note.read(INLINE_BYTES).decode("utf-8", errors="replace").rstrip("\n")
        excerpt = (
            "The full note follows between the markers - read it now:\n\n"
            f"----- BEGIN HANDOFF NOTE -----\n{body}\n----- END HANDOFF NOTE -----"
        )
    else:
        excerpt = (
            f"OVERSIZE: this note is {info.st_size} bytes, above the "
            f"{INLINE_BYTES}-byte inline cap. Read the full note for details."
        )
        headers = []
        for line in note:
            if line.startswith((b"# ", b"## ")):
                title = line.lstrip(b"# ").rstrip(b"\r\n").decode("utf-8", errors="replace")
                headers.append("  - " + title)
                if len(headers) == MAX_HEADERS:
                    break
        if headers:
            excerpt += "\n\nSections:\n" + "\n".join(headers)
    hours = age_hours(info)
    return {
        "age_hours": hours,
        "age_label": age_label(hours),
        "stale": hours >= STALE_HOURS,
        "excerpt": excerpt,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify the file without reading it")
    mode.add_argument("--preview", action="store_true", help="print the Claude startup preview as JSON")
    mode.add_argument("--list-siblings", action="store_true", help="list eligible sibling paths and ages")
    args = parser.parse_args()
    try:
        if args.list_siblings:
            list_siblings()
            return 0
        with open_note(worktree_root()) as (note, info):
            if args.preview:
                print(json.dumps(claude_preview(note, info)))
            elif not args.check:
                shutil.copyfileobj(note, sys.stdout.buffer)
    except (OSError, ValueError, subprocess.CalledProcessError):
        message = (
            "Unable to list sibling handoffs." if args.list_siblings
            else "No readable, ignored local handoff is available."
        )
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
