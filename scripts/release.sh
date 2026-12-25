#!/usr/bin/env bash
# Publishes the version in frontend/package.json on GitHub, so that every installed OmniHub offers it.
# Usage: scripts/release.sh <folder with the installer files> <OmniHub.apk> <notes.md>
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
files="${1:?folder with the installer files}"; apk="${2:?OmniHub.apk}"; notes="${3:?file with the notes}"
v="$(sed -nE 's/^ *"version": "([0-9.]+)".*/\1/p' "$here/frontend/package.json" | head -1)"
grep -q "\"$v\"" "$here/backend/omnihub/__init__.py" || { echo "The engine has another version than the app ($v)."; exit 1; }
setup="$files/OmniHub-Setup-$v.exe"
for f in "$setup" "$setup.blockmap" "$files/latest.yml" "$apk" "$notes"; do [ -s "$f" ] || { echo "Missing: $f"; exit 1; }; done
grep -q "^version: $v" "$files/latest.yml" || { echo "latest.yml is for another version."; exit 1; }
gh release create "v$v" "$setup" "$setup.blockmap" "$files/latest.yml" "$apk" --repo skibitii/omnihub --title "OmniHub $v" --notes-file "$notes"
