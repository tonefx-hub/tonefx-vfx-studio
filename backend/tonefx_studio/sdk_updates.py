"""Check the published SDK revision before starting the Studio, then update only when needed."""
import importlib.metadata
import importlib.util
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

PACKAGE = "tonefx-vfx-sdk"
REPOSITORY = "https://github.com/ricardojlrufino/tonefx-vfx-effects-sdk"
REQUIREMENT = f"{PACKAGE}[emu,preview,pedal] @ git+{REPOSITORY}@main"
COMMITS = "https://api.github.com/repos/ricardojlrufino/tonefx-vfx-effects-sdk/commits/main"


def installed_revision():
    try:
        distribution = importlib.metadata.distribution(PACKAGE)
    except importlib.metadata.PackageNotFoundError:
        return False, None
    try:
        source = json.loads(distribution.read_text("direct_url.json") or "{}")
        revision = (source.get("vcs_info") or {}).get("commit_id")
    except (TypeError, ValueError):
        revision = None
    return True, revision


def latest_revision():
    request = urllib.request.Request(COMMITS, headers={"Accept": "application/vnd.github+json", "User-Agent": "ToneFX-VFX-Studio"})
    with urllib.request.urlopen(request, timeout=5) as response:
        revision = json.load(response).get("sha")
    if not isinstance(revision, str) or len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        raise ValueError("invalid SDK revision")
    return revision


def installer_command():
    if importlib.util.find_spec("pip") is not None:
        return [sys.executable, "-m", "pip", "install", "--upgrade", "--no-input", "--disable-pip-version-check", REQUIREMENT]
    uv = shutil.which("uv")
    if uv:
        return [uv, "pip", "install", "--python", sys.executable, "--upgrade-package", PACKAGE, REQUIREMENT]
    raise RuntimeError("Nenhum instalador disponível: instale pip ou uv neste ambiente Python.")


def ensure_latest():
    installed, current = installed_revision()
    print("Verificando atualizações do SDK…", flush=True)
    try:
        latest = latest_revision()
    except (OSError, ValueError, urllib.error.URLError):
        if not installed:
            raise RuntimeError("Não foi possível acessar o SDK e ele ainda não está instalado.") from None
        print("Não foi possível verificar atualizações; usando o SDK instalado.", flush=True)
        return
    if current == latest:
        print("SDK atualizado (%s)." % latest[:7], flush=True)
        return
    print("Atualizando o SDK para a versão publicada mais recente…", flush=True)
    try:
        subprocess.run(installer_command(), check=True, timeout=300)
        available, revision = installed_revision()
        if not available or revision == current:
            raise RuntimeError("O instalador não atualizou o SDK.")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        if not installed_revision()[0]:
            raise RuntimeError("Não foi possível instalar o SDK.") from error
        print("Não foi possível atualizar o SDK; continuando com a versão instalada.", flush=True)
        return
    print("SDK atualizado (%s)." % (revision[:7] if revision else "main"), flush=True)
