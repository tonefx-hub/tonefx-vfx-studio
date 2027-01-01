#!/usr/bin/env bash
# Everything a release carries, in dist/release/. Needs what build_windows.sh and build_windows_installer.sh need.
#   scripts/build_release.sh <tag, v + the version of the studio> [git ref, default HEAD]
#   tonefx-vfx-studio-launcher.zip                     installs the studio. The name never changes: releases/latest/download/ finds it
#   tonefx-vfx-studio-<tag>-windows-x64-portatil.zip   nothing to install, works offline
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
TAG=${1:?usage: build_release.sh <tag> [git ref]}
REF=${2:-HEAD}
[[ $TAG =~ ^v[0-9][0-9A-Za-z.-]*$ ]] || { echo "bad tag: $TAG" >&2; exit 1; }
for f in pyproject.toml:version backend/tonefx_studio/__init__.py:__version__; do
  have=$(git -C "$ROOT" show "$REF:${f%:*}" | sed -nE "s/^${f#*:} = \"(.*)\"$/\1/p" | head -1)
  # v0.2.0-rc1 is a pre-release of 0.2.0
  [[ ${TAG%%-*} == "v$have" ]] || { echo "the tag is $TAG, but ${f%:*} says $have" >&2; exit 1; }
done

OUT=$ROOT/dist/release
rm -rf "$OUT"; mkdir -p "$OUT"
"$ROOT/scripts/build_windows_installer.sh" "$REF" "$OUT/tonefx-vfx-studio-launcher.zip"
"$ROOT/scripts/build_windows.sh" "$REF" "$OUT/tonefx-vfx-studio-$TAG-windows-x64-portatil.zip"
ls -lh "$OUT"
