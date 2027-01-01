#!/usr/bin/env bash
# Small Windows x64 package: a window installs Python (if there is none), the libraries and Claude Code on the target.
#   scripts/build_windows_installer.sh [git ref, default HEAD] [output .zip]
# Needs git, npm, uv, python3 and ImageMagick. build_windows.sh makes the other one, with everything inside.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
REF=${1:-HEAD}
COMMIT=$(git -C "$ROOT" rev-parse --short "$REF^{commit}")
OUT=$(realpath -m "${2:-$ROOT/dist/tonefx-vfx-studio-windows-x64-instalador-$COMMIT.zip}")
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
PKG=$TMP/pkg/tonefx-vfx-studio-instalador
APP=$PKG/app SETUP=$PKG/instalador
mkdir -p "$APP" "$SETUP" "$(dirname "$OUT")"
git -C "$ROOT" archive "$COMMIT" | tar -x -C "$APP"

echo "== interface"
(cd "$APP/frontend" && npm ci --no-audit --no-fund && npm run build && rm -rf node_modules) >"$TMP/npm.log" 2>&1 & npm_job=$!

echo "== SDK and the list of libraries"
python3 - "$APP/pyproject.toml" "$TMP" <<'PY'
import pathlib, re, sys, tomllib
deps = tomllib.load(open(sys.argv[1], "rb"))["project"]["dependencies"]
sdk = next(d for d in deps if d.startswith("tonefx-vfx-sdk"))
name, url, branch = re.fullmatch(r"(\S+) @ git\+(.+)@([^@]+)", sdk).groups()
out = pathlib.Path(sys.argv[2])
(out / "sdk").write_text("%s\n%s\n%s\n" % (name, url, branch))
(out / "deps.in").write_text("\n".join(d for d in deps if d != sdk) + "\n")
PY
{ read -r SDK; read -r URL; read -r BRANCH; } <"$TMP/sdk"
git clone -q --depth 1 --branch "$BRANCH" "$URL" "$TMP/sdk-src"   # the target has no Git: the SDK goes as a wheel
uv build -q --wheel --out-dir "$SETUP" "$TMP/sdk-src"
rm -f "$SETUP/.gitignore"
echo "$SDK @ file://$(echo "$SETUP"/tonefx_vfx_sdk-*.whl)" >>"$TMP/deps.in"
# exact versions, with their hashes, for every Python that the installer accepts
uv pip compile -q --universal --python-version 3.10 --only-binary :all: --generate-hashes --no-annotate --no-header \
  --no-emit-package tonefx-vfx-sdk "$TMP/deps.in" -o "$SETUP/requirements.txt"

cp "$APP"/scripts/windows/{instalar.ps1,etapas.ps1,INICIAR.bat} "$SETUP"
cp "$APP/scripts/windows/INSTALAR.bat" "$PKG"
sed -i 's/$/\r/' "$PKG"/*.bat "$SETUP"/*.bat
sed -i '1s/^/\xEF\xBB\xBF/; s/$/\r/' "$SETUP"/*.ps1                # without the BOM, PowerShell 5.1 misreads the accents
convert "$APP/frontend/public/icon-512.png" -define icon:auto-resize=256,48,32,16 "$SETUP/tonefx.ico"
wait $npm_job || { cat "$TMP/npm.log"; exit 1; }

echo "== zip"
rm -f "$OUT"
python3 - "$TMP/pkg" "$OUT" <<'PY'
import pathlib, sys, zipfile
root = pathlib.Path(sys.argv[1])
with zipfile.ZipFile(sys.argv[2], "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for f in sorted(root.rglob("*")):
        if f.is_file():
            z.write(f, f.relative_to(root))
PY
ls -lh "$OUT"
