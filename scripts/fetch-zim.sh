#!/usr/bin/env bash
# Download a ZIM archive into data/zim and verify its SHA-256.
#
# Usage:
#   scripts/fetch-zim.sh <url> <sha256> [dest_dir]
#
# Resumes partial downloads. Uses aria2c when available, curl otherwise.
set -euo pipefail

if [[ $# -lt 2 ]]; then
  echo "usage: $0 <url> <sha256> [dest_dir]" >&2
  exit 2
fi

URL="$1"
EXPECTED="$2"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${3:-$ROOT/data/zim}"
NAME="$(basename "${URL%%\?*}")"

mkdir -p "$DEST"
cd "$DEST"

if [[ -f "$NAME" ]]; then
  echo "archive already present: $DEST/$NAME"
else
  echo "downloading $NAME"
  if command -v aria2c >/dev/null 2>&1; then
    aria2c -x 8 -s 8 -k 4M --continue=true --file-allocation=none \
      --summary-interval=30 "$URL"
  else
    curl -fL --retry 5 --retry-delay 5 --connect-timeout 30 \
      --continue-at - -o "$NAME.part" "$URL"
    mv "$NAME.part" "$NAME"
  fi
fi

if command -v sha256sum >/dev/null 2>&1; then
  echo "$EXPECTED  $NAME" | sha256sum -c -
else
  echo "$EXPECTED  $NAME" | shasum -a 256 -c -
fi

echo "OK: $DEST/$NAME"
