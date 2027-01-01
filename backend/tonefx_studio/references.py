"""The files a person gives the assistant with a request: images or instructions (pdf, txt) and one reference audio.
They are checked and staged when chosen in the dialog, and copied to effects/<id>/references/ when the effect is created, so
later requests about the same effect still see them."""
import re
import shutil
import time
import uuid
from pathlib import Path

from . import projects
from .config import HOME

STAGED = HOME / "references"
IMAGES = (".png", ".jpg", ".webp", ".gif")          # what Claude reads; the page converts the others to PNG
DOCS = (".pdf", ".txt", *IMAGES)
AUDIO = (".wav", ".mp3", ".flac", ".ogg")
LIMITS = {".pdf": 20 << 20, ".txt": 1 << 20, **{s: 20 << 20 for s in IMAGES}, **{s: 60 << 20 for s in AUDIO}}
MAX_BYTES = max(LIMITS.values())
MAX_DOCS = 5
KEEP_SECONDS = 24 * 3600                 # a staged file nobody used
ID = re.compile(r"^[0-9a-f]{32}$")


class BadReference(Exception):
    pass


def _safe_name(name: str, suffix: str) -> str:
    """the name goes into the assistant's request and onto the disk: plain characters only"""
    stem = re.sub(r"[^A-Za-z0-9]+", "-", re.split(r"[\\/]", name)[-1][: -len(suffix)]).strip("-")[:40]
    return (stem or "arquivo") + suffix


def _image_type(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def _check(data: bytes, suffix: str) -> bytes:
    if suffix == ".pdf" and not data.startswith(b"%PDF-"):
        raise BadReference("o arquivo não é um PDF válido")
    if suffix == ".txt":
        if b"\0" in data:
            raise BadReference("o arquivo não é um texto UTF-8")
        try:
            return data.decode("utf-8-sig").encode("utf-8")
        except UnicodeDecodeError:
            raise BadReference("o arquivo não é um texto UTF-8")
    return data


def _purge() -> None:
    if STAGED.is_dir():
        for d in STAGED.iterdir():
            if ID.match(d.name) and d.stat().st_mtime < time.time() - KEEP_SECONDS:
                shutil.rmtree(d, ignore_errors=True)


def stage(data: bytes, name: str, kind: str) -> dict:
    given = Path(name).suffix
    suffix = given.lower()
    allowed = AUDIO if kind == "audio" else DOCS
    if kind == "document" and suffix not in (".pdf", ".txt"):
        suffix = _image_type(data) or ""                 # the content decides: a JPEG named .png would be refused by Claude
    if suffix not in allowed:
        raise BadReference("formato não aceito: use %s" % ", ".join(s[1:] for s in allowed))
    if not data:
        raise BadReference("o arquivo está vazio")
    if len(data) > LIMITS[suffix]:
        raise BadReference("arquivo grande demais (máximo %d MB)" % (LIMITS[suffix] >> 20))
    data = _check(data, suffix)
    _purge()
    rid = uuid.uuid4().hex
    d = STAGED / rid
    d.mkdir(parents=True)
    path = d / _safe_name(name[: len(name) - len(given)] + suffix, suffix)
    path.write_bytes(data)
    if kind == "audio":
        try:
            import soundfile
            if soundfile.info(str(path)).frames <= 0:
                raise ValueError("empty")
        except Exception:
            shutil.rmtree(d, ignore_errors=True)
            raise BadReference("não foi possível ler o áudio")
    return {"id": rid, "name": name, "kind": kind, "size": len(data)}


def _staged(rid: str) -> Path:
    d = STAGED / rid
    found = [f for f in d.iterdir() if f.is_file()] if ID.match(rid) and d.is_dir() else []
    if len(found) != 1:
        raise BadReference("um anexo não está mais disponível: escolha o arquivo de novo")
    return found[0]


def check(ids: list[str]) -> list[Path]:
    """the staged files, or why they cannot be used"""
    files = [_staged(r) for r in dict.fromkeys(ids)]
    audio = [f for f in files if f.suffix in AUDIO]
    if len(audio) > 1 or len(files) - len(audio) > MAX_DOCS:
        raise BadReference("use até %d arquivos de referência e um áudio" % MAX_DOCS)
    return files


def discard(rid: str) -> None:
    if ID.match(rid):
        shutil.rmtree(STAGED / rid, ignore_errors=True)


def attach(pid: str, files: list[Path]) -> None:
    """copies, not moves: creating can be tried again with the same files"""
    if not files:
        return
    d = projects.folder(pid) / "references"
    d.mkdir(exist_ok=True)
    for n, f in enumerate(files, 1):
        shutil.copyfile(f, d / ("%d-%s" % (n, f.name)))


def of(pid: str) -> tuple[list[str], list[str]]:
    """-> (documents, audio) of an effect, as paths relative to the workspace. Only names this module writes: a note or a script
    the assistant leaves in the folder is not a reference"""
    d = projects.folder(pid) / "references"
    names = sorted(f.name for f in d.iterdir() if f.is_file() and re.match(r"^\d+-[A-Za-z0-9-]+\.[a-z0-9]+$", f.name)) if d.is_dir() else []
    rel = "effects/%s/references/" % pid
    return ([rel + n for n in names if n.endswith(DOCS)], [rel + n for n in names if n.endswith(AUDIO)])
