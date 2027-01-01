#!/usr/bin/env bash
# Everything a release carries, in dist/release/. Needs what build_windows.sh and build_windows_installer.sh need.
#   scripts/build_release.sh <tag, v + the version of the studio> [git ref, default HEAD]
#   tonefx-vfx-studio-instalar.zip                     downloads the latest release and installs it
#   tonefx-vfx-studio-<tag>-windows-x64-instalador.zip the same, with the studio inside: what the one above downloads
#   tonefx-vfx-studio-<tag>-windows-x64-portatil.zip   nothing to install, works offline
#   latest.txt                                         "<tag> <file> <sha256>", read by the installer (etapas.ps1, Step-Package)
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
FULL=tonefx-vfx-studio-$TAG-windows-x64-instalador.zip
rm -rf "$OUT"; mkdir -p "$OUT"
"$ROOT/scripts/build_windows_installer.sh" "$REF" "$OUT/$FULL"
"$ROOT/scripts/build_windows.sh" "$REF" "$OUT/tonefx-vfx-studio-$TAG-windows-x64-portatil.zip"

python3 - "$OUT/$FULL" "$OUT/tonefx-vfx-studio-instalar.zip" <<'PY'
import sys, zipfile
top = "tonefx-vfx-studio-instalador/"
names = [top + n for n in ("INSTALAR.bat", "instalador/instalar.ps1", "instalador/etapas.ps1", "instalador/tonefx.ico")]
with zipfile.ZipFile(sys.argv[1]) as full, zipfile.ZipFile(sys.argv[2], "w", zipfile.ZIP_DEFLATED, compresslevel=9) as small:
    for n in names:
        small.writestr(full.getinfo(n), full.read(n), zipfile.ZIP_DEFLATED)
PY
echo "$TAG $FULL $(sha256sum "$OUT/$FULL" | cut -d' ' -f1)" >"$OUT/latest.txt"
ls -lh "$OUT"
