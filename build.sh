#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"

PYTHON="${PYTHON:-python3}"
APP="${APP:-Bluetti Monitor.app}"

REAL=$("$PYTHON" -c 'import os, sys; print(os.path.realpath(sys.executable))')
VERSION=$("$PYTHON" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
CONFIG="${REAL:h}/python${VERSION}-config"

if [ ! -x "$CONFIG" ]; then
    echo "python${VERSION}-config was not found next to $REAL."
    echo "Install Python with Homebrew (brew install python) or set PYTHON to one that ships it."
    exit 1
fi

if [ ! -d .venv ]; then
    "$PYTHON" -m venv .venv
fi
./.venv/bin/pip install --quiet --disable-pip-version-check -r requirements.txt

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp Info.plist "$APP/Contents/Info.plist"
cp assets/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"

cc launcher.c -o "$APP/Contents/MacOS/BluettiMonitor" \
    -DPROJECT_DIR="\"$PWD\"" \
    $("$CONFIG" --includes) \
    $("$CONFIG" --ldflags --embed)

codesign --force --sign - "$APP"
echo "built $APP"
