#!/bin/sh
# macOS one-click start: double-click this file in Finder.
# Same launcher as start.sh; Finder runs .command files in Terminal.
cd "$(dirname "$0")" || exit 1

for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        exec "$candidate" launch.py "$@"
    fi
done

echo "Python 3 was not found. Install it, then double-click this file again."
exit 1
