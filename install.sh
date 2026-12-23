#!/usr/bin/env bash
# POSIX entry point for the one installer (task M16-01). It only locates a Python interpreter and hands the
# arguments to install.py, which does all the work. Nothing is installed here, so this file stays a stub
# and cannot drift from the real installer. Standard library only, no shell-only logic of its own.
#
#   bash install.sh --agent claude --workspace ~/projects/my-project
#
# Exit status is install.py's: 0 installed, 2 refused by preflight, 3 already installed.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# `python` is tried before `python3` on purpose: on Windows, `python3` is often an MSYS/Cygwin build that has
# no matching wheels and tries to compile the locked set from source, while `python` is the native install
# that does. On Linux the first candidate is simply absent and `python3` is used.
for candidate in python python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
        exec "$candidate" "$here/install.py" "$@"
    fi
done

echo "install.sh: no python or python3 on PATH. Install Python 3.12 or newer, then run this again." >&2
echo "install.sh: the installer itself needs nothing beyond the Python standard library." >&2
exit 2
