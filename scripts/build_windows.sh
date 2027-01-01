#!/usr/bin/env bash
# Portable Windows x64 package: Python, the SDK, its compiler and every library inside. Nothing to install on the target.
#   scripts/build_windows.sh [git ref, default HEAD] [output .zip]
# Needs git, curl, npm, uv and python3. Runs on Linux: the Windows wheels are chosen by uv.
set -euo pipefail

PY_TAG=20261215 PY_VERSION=3.12.16
PY_SHA=51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da
PY_FILE="cpython-$PY_VERSION+$PY_TAG-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"

ROOT=$(cd "$(dirname "$0")/.." && pwd)
REF=${1:-HEAD}
COMMIT=$(git -C "$ROOT" rev-parse --short "$REF^{commit}")
OUT=$(realpath -m "${2:-$ROOT/dist/tonefx-vfx-studio-windows-x64-$COMMIT.zip}")
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
APP=$TMP/pkg/tonefx-vfx-studio
mkdir -p "$APP" "$(dirname "$OUT")"
git -C "$ROOT" archive "$COMMIT" | tar -x -C "$APP"

echo "== interface and Python"
(cd "$APP/frontend" && npm ci --no-audit --no-fund && npm run build && rm -rf node_modules) >"$TMP/npm.log" 2>&1 & npm_job=$!
curl -fsSL --retry 3 -o "$TMP/python.tar.gz" \
  "https://github.com/astral-sh/python-build-standalone/releases/download/$PY_TAG/${PY_FILE/+/%2B}"
echo "$PY_SHA  $TMP/python.tar.gz" | sha256sum -c -
tar -xzf "$TMP/python.tar.gz" -C "$APP"                       # -> python/
wait $npm_job || { cat "$TMP/npm.log"; exit 1; }

echo "== libraries for Windows"
SITE=$APP/python/Lib/site-packages
python3 - "$APP/pyproject.toml" >"$TMP/requirements.txt" <<'PY'
import sys, tomllib
p = tomllib.load(open(sys.argv[1], "rb"))["project"]
print(*p["dependencies"], *p["optional-dependencies"]["dev"], sep="\n")
PY
# only the SDK (pure Python) is built from source: anything else must have a wheel for Windows
uv pip install -q --python-platform x86_64-pc-windows-msvc --python-version "${PY_VERSION%.*}" --target "$SITE" \
  --only-binary :all: --no-binary tonefx-vfx-sdk --link-mode copy -r "$TMP/requirements.txt"
rm -rf "$SITE/bin"                                            # launchers of the build machine
if grep -lE '^Tag: .*(linux|macosx)' "$SITE"/*.dist-info/WHEEL; then echo "packages of another system" >&2; exit 1; fi
echo '../../../backend' >"$SITE/tonefx-studio.pth"            # relative: the folder can be moved

# vfx-sdk for the AI assistant: .cmd for cmd/PowerShell, the plain script for Git Bash
mkdir -p "$APP/python/Scripts"
printf '@"%%~dp0..\\python.exe" -m tonefx_vfx %%*\r\n' >"$APP/python/Scripts/vfx-sdk.cmd"
printf '#!/bin/sh\nexec "$(dirname "$0")/../python.exe" -m tonefx_vfx "$@"\n' >"$APP/python/Scripts/vfx-sdk"
chmod +x "$APP/python/Scripts/vfx-sdk"

# the SDK inside is the one tested with this package: updating it would need Git on the target
cat >"$APP/INICIAR.bat" <<'BAT'
@echo off
cd /d "%~dp0"
rem a janela preta fica minimizada; fechar a janela do estudio encerra as duas
start "ToneFX VFX Studio" /min cmd /c "python\python.exe -m tonefx_studio --window --no-sdk-update %* || pause"
BAT
cat >"$APP/TESTAR.bat" <<'BAT'
@echo off
cd /d "%~dp0"
python\python.exe -m pytest -p no:cacheprovider %*
pause
BAT
sed -i 's/$/\r/' "$APP"/*.bat

echo "== zip"
rm -f "$OUT"
python3 - "$TMP/pkg" "$OUT" <<'PY'
import pathlib, sys, zipfile
root = pathlib.Path(sys.argv[1])
with zipfile.ZipFile(sys.argv[2], "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for f in sorted(root.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            z.write(f, f.relative_to(root))
PY
ls -lh "$OUT"
