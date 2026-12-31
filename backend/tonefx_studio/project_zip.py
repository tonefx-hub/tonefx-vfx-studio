"""Import an effect from a .zip: a project exported by the original studio (effect.c + manifest.json + fxstudio.json), or an
effect folder of the SDK zipped by hand. Nothing in the zip is trusted: only those names are read, with size limits, no path of
the zip is ever used to write, and the effect gets a new id (it is another effect)."""
import io
import json
import re
import zipfile
import zlib

from . import cparams, pedals, projects

MAX_ZIP = 8 << 20
BINARY_FORMAT = "fx-studio-binary-package"
KEPT = {"name": str, "category": str, "block": str, "description": dict, "origin": str}     # of an SDK manifest ("manifest": 2)
KEPT_V1 = {"description": dict, "origin": str}       # the original studio writes name, category and slot into the C as well


def _bad(message):
    return projects.BadRequest(message)


def _text(z, entry, limit):
    base = entry.filename.rsplit("/", 1)[-1]
    if entry.file_size > limit:
        raise _bad("%s: grande demais (máximo %d KB)" % (base, limit >> 10))
    try:
        return z.read(entry).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _bad("%s não é texto UTF-8 válido" % base)
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError):    # damaged, encrypted, unknown method
        raise _bad("não foi possível ler %s: o zip está danificado ou tem senha" % base)


def _object(z, entry):
    try:
        data = json.loads(_text(z, entry, projects.MAX_MANIFEST))
    except (ValueError, RecursionError):
        raise _bad("%s não é JSON válido" % entry.filename.rsplit("/", 1)[-1])
    if not isinstance(data, dict):
        raise _bad("%s não é um objeto JSON" % entry.filename.rsplit("/", 1)[-1])
    return data


def _targets(manifest):
    """the pedals of the manifest that this SDK builds for, without ids of their own"""
    if manifest.get("manifest") == 2:
        wanted = manifest.get("targets")
        if not isinstance(wanted, dict) or not all(isinstance(v, dict) for v in wanted.values()):
            raise _bad('o manifest.json precisa de "targets"')
    else:
        wanted = {str(manifest.get("target") or "gp150"): {}}        # projects made before the field existed are for the GP-150
    known = {t: {k: v for k, v in o.items() if k != "id"} for t, o in wanted.items() if t in pedals.targets()}
    if not known:
        raise _bad("o SDK instalado não compila para o pedal deste efeito (%s)" % (", ".join(wanted) or "nenhum indicado"))
    return known


def read(data: bytes) -> tuple[str, str, dict]:
    """-> (title, C source, what goes into manifest.json); BadRequest says what is wrong"""
    if len(data) > MAX_ZIP:
        raise _bad("arquivo grande demais (máximo %d MB)" % (MAX_ZIP >> 20))
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, NotImplementedError, ValueError):
        raise _bad("isso não é um arquivo .zip")
    with z:
        # the files at the top of the zip or in one folder of it, as when a folder is zipped
        found = {i.filename: i for i in z.infolist() if not i.is_dir() and i.filename.count("/") <= 1}
        if "fxstudio.json" in found and _object(z, found["fxstudio.json"]).get("format") == BINARY_FORMAT:
            raise _bad("este zip é um pacote de módulos binários, sem código-fonte: o Studio só importa efeitos em C")
        manifests = [n for n in found if n.rsplit("/", 1)[-1] == "manifest.json"]
        if not manifests:
            raise _bad("falta manifest.json no zip")
        if len(manifests) > 1:
            raise _bad("o zip tem mais de um efeito: importe um de cada vez")
        base = manifests[0][: -len("manifest.json")]
        manifest = _object(z, found[manifests[0]])
        info = _object(z, found[base + "fxstudio.json"]) if base + "fxstudio.json" in found else {}

        sources = manifest.get("sources") or ["effect.c"]
        if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
            raise _bad('"sources" do manifest.json é inválido')
        if len(sources) > 1 or manifest.get("cflags"):
            raise _bad("o Studio só importa efeitos com um único arquivo C e sem cflags")
        name = re.split(r"[\\/]", sources[0])[-1]
        if not name.endswith(".c") or base + name not in found:
            raise _bad("falta o código no zip (%s, indicado em sources do manifest.json)" % (name or "effect.c"))
        source = _text(z, found[base + name], projects.MAX_SOURCE)
    if not cparams.is_portable(source):
        raise _bad("este efeito usa a interface antiga do fx-studio, que o SDK não compila: "
                   "o código precisa ser portado para vfx_effect.h antes de importar")

    kept = KEPT if manifest.get("manifest") == 2 else KEPT_V1
    fields = {k: manifest[k] for k, kind in kept.items() if isinstance(manifest.get(k), kind) and manifest[k]}
    fields["targets"] = _targets(manifest)
    titles = (info.get("title"), manifest.get("title"), manifest.get("name"))
    title = next((t.strip() for t in titles if isinstance(t, str) and t.strip()), "")
    return title, source, fields


async def import_zip(data: bytes, title: str = "") -> dict:
    """a new effect from the zip; everything is checked before the folder is made"""
    found, source, fields = read(data)
    return await projects.create_from(title.strip() or found or "Efeito importado", source, fields)
