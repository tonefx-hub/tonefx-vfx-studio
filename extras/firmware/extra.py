"""Extra: the GP-150's firmware, for people who want to flash their pedal from the studio.

It is optional: delete this folder and the studio works the same, without the menu entry. Its code (gp150/) is the
GP-150 device package of fx-studio, loaded from here only; nothing in the core imports it.

  status     the firmware loaded, the pedal as the computer sees it, and what is still missing
  upload     a .bin of the GP-150 (or GP-180), checked before it is kept (one at a time)
  flash      writes the loaded .bin over USB with the same checks as before: refused without the golden reference
             files of the frame generator ($GP150_FLASH_CAPTURE, $GP150_FLASH_REF_BIN), and only after the person types GRAVAR

Generating a firmware with the effects of the SDK is NOT here yet: the old export takes build folders of the old SDK
(module.elf), and the .vfx files of the SDK must be proven inside an image first (plan, step 11).
"""
import hashlib
import json
import sys
import threading
from pathlib import Path

from fastapi import HTTPException, Request
from pydantic import BaseModel

from tonefx_studio.config import HOME

HERE = Path(__file__).resolve().parent
INFO = {"title": "Firmware da GP-150", "menu": "Extras › Firmware"}
KEEP = HOME / "firmware"
MAX_BIN = 16 << 20
CONFIRM = "GRAVAR"

_dev = None
_job = {"state": "idle", "events": [], "error": None}
_lock = threading.Lock()


def device():
    global _dev
    if _dev is None:
        p = str(HERE / "gp150")
        if p not in sys.path:
            sys.path.insert(0, p)
        from core.studio import DEVICE
        _dev = DEVICE
    return _dev


def _current():
    meta = KEEP / "current.json"
    if not meta.is_file():
        return None
    return json.loads(meta.read_text(encoding="utf-8"))


def _pedal():
    try:
        return device().pedal_status()
    except Exception as e:                       # no USB, no MIDI device, another system: the page says why
        return {"error": str(e)}


def _status():
    cur = _current()
    dev = device()
    return {
        "loaded": cur is not None,
        "image": cur,
        "flash_ready": bool(dev.flash_ready()),
        "pedal": _pedal(),
        "generate": {"ready": False, "why": "gerar firmware com os efeitos do SDK ainda não está pronto (etapa 11 do plano)"},
    }


def register(app):
    @app.get("/api/extras/firmware")
    def status():
        return _status()

    @app.post("/api/extras/firmware", status_code=201)
    async def upload(request: Request):
        blob = await request.body()
        if not blob:
            raise HTTPException(422, {"message": "envie o arquivo .bin no corpo da requisição"})
        if len(blob) > MAX_BIN:
            raise HTTPException(422, {"message": "o arquivo tem mais de 16 MB: não é um firmware da GP-150"})
        try:
            image = device().open_image(blob)
        except ValueError as e:
            raise HTTPException(422, {"message": str(e)})
        KEEP.mkdir(parents=True, exist_ok=True)
        sha = hashlib.sha256(blob).hexdigest()
        (KEEP / "current.bin").write_bytes(blob)
        info = {"sha256": sha, "size": len(blob), "model": image.info.get("model"), "version": image.info.get("version")}
        (KEEP / "current.json").write_text(json.dumps(info), encoding="utf-8")
        return _status()

    @app.delete("/api/extras/firmware", status_code=204)
    def forget():
        for p in (KEEP / "current.bin", KEEP / "current.json"):
            p.unlink(missing_ok=True)

    class FlashReq(BaseModel):
        confirm: str

    @app.post("/api/extras/firmware/flash", status_code=202)
    def flash(body: FlashReq):
        if body.confirm != CONFIRM:
            raise HTTPException(422, {"message": "para gravar, digite %s" % CONFIRM})
        if _current() is None:
            raise HTTPException(409, {"message": "carregue um firmware antes"})
        if not device().flash_ready():
            raise HTTPException(409, {"message": "faltam os arquivos de referência do teste de gravação "
                                                 "($GP150_FLASH_CAPTURE e $GP150_FLASH_REF_BIN): nada foi enviado ao pedal"})
        with _lock:
            if _job["state"] == "running":
                raise HTTPException(409, {"message": "já há uma gravação em andamento"})
            _job.update(state="running", events=[], error=None)
        threading.Thread(target=_flash, daemon=True).start()
        return _flash_state()

    @app.get("/api/extras/firmware/flash")
    def flash_state():
        return _flash_state()


def _flash_state():
    return {"state": _job["state"], "events": list(_job["events"]), "error": _job["error"]}


def _flash():
    dev = device()

    def emit(event):
        _job["events"].append(event)
    try:
        dev.flash(str(KEEP / "current.bin"), str(KEEP / "flash-trace.txt"), emit)
        _job.update(state="done")
    except Exception as e:                       # FlashFail carries the step and the message; both reach the page as text
        _job.update(state="failed", error=str(e))
