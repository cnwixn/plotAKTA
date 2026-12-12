#!/bin/sh
# Linux / macOS one-click start: sh start.sh   (or ./start.sh once it is executable)
cd "$(dirname "$0")" || exit 1

for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        exec "$candidate" launch.py "$@"
    fi
done

echo "Python 3 was not found. Install it, then run this file again."
exit 1
