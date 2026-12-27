"""Read the current worktree's ignored, local handoff as file data."""

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import time


INLINE_BYTES = 10 * 1024
MAX_HEADERS = 9


def open_note():
    root = subprocess.check_output(["git", "rev-parse", "--show-toplevel"])
    os.chdir(os.fsdecode(root.removesuffix(b"\n")))
    # check-ignore consults this worktree's index and excludes tracked files.
    subprocess.run(
        ["git", "check-ignore", "-q", "--", ".claude/handoff.md"],
        check=True,
    )
    directory = os.open(".claude", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Anchor lookup to the opened directory. O_NONBLOCK also lets us
        # reject a FIFO without waiting for another process to open it.
        fd = os.open(
            "handoff.md", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
    finally:
        os.close(directory)
    return os.fdopen(fd, "rb")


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
    age_hours = max(0, int((time.time() - info.st_mtime) / 3600))
    return {"age_hours": age_hours, "excerpt": excerpt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify the file without reading it")
    mode.add_argument("--preview", action="store_true", help="print the Claude startup preview as JSON")
    args = parser.parse_args()
    try:
        with open_note() as note:
            info = os.fstat(note.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("expected a regular file with a single link")
            if args.preview:
                print(json.dumps(claude_preview(note, info)))
            elif not args.check:
                shutil.copyfileobj(note, sys.stdout.buffer)
    except (OSError, ValueError, subprocess.CalledProcessError):
        print("No readable, ignored local handoff is available.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
