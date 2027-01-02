"""The local web API the studio's screens use. The screens keep the original studio's shapes; what they show comes from the
SDK (sdk.py) and the library folder (projects.py). Device-specific things (slots, firmware, flashing) are not here: they are
extras (extras/<id>/), loaded only when they are installed."""
import asyncio
import json
import math
import mimetypes
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import ipaddress
import os
import secrets

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware

from . import __version__, ai_login, clips, desktop_bundle, device, live, login, mcp, params, pedals, project_zip, projects, publication, references, sdk
from .ai import ASSISTANT
from .config import FRONTEND, HOST, PORT, WORKSPACE
from .extras import LOADED, load_extras

LOCAL = {"localhost", "127.0.0.1", "::1"}
MARK = "x-tonefx-studio"            # every change must carry it: a browser page of another site cannot send it without a preflight
TEMPLATES = [
    {"id": "blank", "title": "Em branco", "description": "Um efeito vazio, com a estrutura mínima.", "menu": None, "params": [], "ai": True},
    {"id": "gain", "title": "Ganho", "description": "Um controle de ganho.", "menu": None, "params": ["Gain"], "ai": False},
    {"id": "drive", "title": "Drive", "description": "Saturação suave com tom e nível.", "menu": None, "params": ["Drive", "Tone", "Level"], "ai": False},
    {"id": "delay", "title": "Delay", "description": "Eco com tempo, realimentação e mistura.", "menu": None, "params": ["Time", "Feedback", "Mix"], "ai": False},
    {"id": "tremolo", "title": "Tremolo", "description": "Modulação de amplitude com taxa e profundidade.", "menu": None, "params": ["Rate", "Depth"], "ai": False},
]


LAN_COOKIE = "tfx_k"

# Windows takes these from the registry, where another program may have left .js as text/plain: the browser then refuses the page
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


def _lan_token_ok(request: Request, host: str) -> str | None:
    """--lan: a phone or another computer on the local network may use the studio with the token printed at start.
    Returns the token when it was given in the link (so the page can keep it in a cookie), "" when the cookie has it, None otherwise."""
    want = os.environ.get("TONEFX_STUDIO_LAN_TOKEN", "")
    if not want:
        return None
    try:
        if not ipaddress.ip_address(host).is_private:      # only addresses of the local network, never a public name
            return None
    except ValueError:
        return None
    if secrets.compare_digest(request.cookies.get(LAN_COOKIE, ""), want):
        return ""
    given = request.query_params.get("k", "")
    if given and secrets.compare_digest(given, want):
        return given
    return None


class Guard(BaseHTTPMiddleware):
    """the studio has no login. By default it answers only this computer (DNS rebinding and cross-site requests refused).
    With --lan it also answers the local network, but only to whoever has the token printed at start."""

    async def dispatch(self, request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
        lan = None
        if host not in LOCAL:
            lan = _lan_token_ok(request, host)
            if lan is None:
                return JSONResponse({"detail": "only this computer may use the studio"}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).hostname not in LOCAL | {host}:
                return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
            if MARK not in request.headers:
                return JSONResponse({"detail": "missing %s header" % MARK}, status_code=403)
        response = await call_next(request)
        if lan:                                            # the link's token becomes a cookie: later requests need no ?k=
            response.set_cookie(LAN_COOKIE, lan, httponly=True, samesite="strict", path="/")
        return response


app = FastAPI(title="ToneFX VFX Studio", version=__version__, docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=mcp.lifespan)
app.add_middleware(Guard)


def _fail(status: int, message: str, fields=None):
    raise HTTPException(status, {"message": message, "errors": fields or []})


def _not_found(pid: str):
    raise HTTPException(404, "effect not found: %s" % pid)


def _folder(pid: str):
    try:
        projects.folder(pid)
    except projects.NotFound:
        _not_found(pid)


def _finite(d: dict) -> dict:
    for k, v in d.items():
        if not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            _fail(422, "the knob %s needs a number" % k)
    return d


# ---- config, SDK, templates

@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__, "workspace": str(WORKSPACE)}


@app.get("/api/config")
def config():
    return {"dry_channel": 0, "rate": clips.RATE, "auth": "local"}


@app.get("/api/sdk")
def sdk_info():
    import tonefx_vfx
    from importlib.resources import files
    headers = {}
    try:
        inc = Path(str(files("tonefx_vfx"))) / "spec" / "include"
        for name in ("vfx_effect.h", "vfx_math.h"):
            p = inc / name
            if p.is_file():
                headers[name] = p.read_text(encoding="utf-8")
    except Exception:
        pass
    return {"files": headers, "symbols": [], "formats": [],
            "limits": {"params": params.MAX_PARAMS, "cost": 0,
                       "names": {"effect": 40, "category": 24, "param": 11}},
            "version": getattr(tonefx_vfx, "__version__", None)}


@app.get("/api/templates")
def templates():
    return TEMPLATES


@app.get("/api/pedals")
def pedal_list():
    """the pedals the SDK builds for, with their slots and what each slot holds in memory"""
    return list(pedals.targets().values())


@app.get("/api/pedals/{target}/slots")
async def pedal_slots(target: str):
    """what the slots of the connected pedal hold (reads only)"""
    try:
        return await device.slots(target)
    except (device.DeviceError, sdk.SdkFailed) as e:
        _fail(422, str(e))


# ---- library

class NewProject(BaseModel):
    title: str
    template: str = "blank"
    prompt: str | None = None
    pedal: str | None = None       # a target id (pedals.py): the pedal the effect is for
    block: str | None = None       # a slot of that pedal: its C enum name (DRIVE, DELAY...)
    references: list[str] = []     # staged files for the assistant (references.py)


class ManifestIn(BaseModel):
    name: str | None = None
    params: list[dict] | None = None
    description: dict | None = None
    origin: str | None = None


class SaveProject(BaseModel):
    title: str | None = None
    manifest: ManifestIn | None = None
    source: str | None = None


class PublicationDetails(BaseModel):
    channel: Literal["community", "verified"] = "community"
    description: str = Field(default="", max_length=1000)
    price: float = Field(default=0, ge=0, le=999.99, allow_inf_nan=False)
    promo_price: float | None = Field(default=None, gt=0, le=999.99, allow_inf_nan=False)
    license: str | None = None
    video: str = Field(default="", max_length=2048)
    cover: str | None = Field(default=None, max_length=140000)
    knob_defaults: bool = True
    tested_on_device: bool = False


class PublishReq(PublicationDetails):
    description: str = Field(min_length=10, max_length=1000)
    knobs: dict[str, float] = {}
    recording: str | None = None
    dry_run: bool = False
    yes: bool = False


class PublicationAction(BaseModel):
    yes: bool = False


class WithdrawPublication(PublicationAction):
    submission: str = Field(min_length=1, max_length=200)


class InstallReq(BaseModel):
    target: str
    slot: int = Field(ge=1, le=999)
    replace: list[int] = []        # the occupied slots the person agreed to replace
    restart: bool = False
    yes: bool = False


class RenderReq(BaseModel):
    recording: str
    knobs: dict[str, float] = {}
    tail: float = 0


class AiReq(BaseModel):
    prompt: str | None = None


@app.get("/api/projects")
def list_projects():
    return projects.list_effects()


@app.post("/api/projects", status_code=201)
async def new_project(body: NewProject):
    if not body.title.strip():
        _fail(422, "give the effect a name")
    if body.template not in {t["id"] for t in TEMPLATES}:
        _fail(422, "unknown template %r" % body.template)
    if body.pedal or body.block:
        target = pedals.get(body.pedal or "")
        if target is None:
            _fail(422, "choose the pedal first")
        if body.block not in {b["block"] for b in target["blocks"]}:
            _fail(422, "the %s has no slot %r" % (target["title"], body.block))
    if body.prompt and body.prompt.strip():
        ai_ready()
    try:
        files = references.check(body.references)
    except references.BadReference as e:
        _fail(422, str(e))
    try:
        p = await projects.create(body.title, body.template, pedal=body.pedal, block=body.block)
    except projects.BadRequest as e:
        _fail(422, str(e))
    if body.prompt and body.prompt.strip():
        slot = next((b["menu"] for b in pedals.get(body.pedal or "")["blocks"] if b["block"] == body.block), None) if body.pedal else None
        context = ("\nPedal: %s. Slot: %s (.block = VFX_%s)." % (pedals.get(body.pedal)["title"], slot, body.block)) if body.pedal else ""
        references.attach(p["id"], files)
        await _start_ai(p["id"], body.prompt.strip() + context)
    return p


@app.post("/api/projects/import", status_code=201)
async def import_project(request: Request, title: str = ""):
    """the body is the .zip itself"""
    try:
        return await project_zip.import_zip(await request.body(), title)
    except projects.BadRequest as e:
        _fail(422, str(e))
    except sdk.SdkFailed as e:
        _fail(422, e.message)


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    try:
        p = projects.get(pid)
    except projects.NotFound:
        _not_found(pid)
    p["ai"] = ASSISTANT.state(pid)["ai"]
    return p


@app.get("/api/projects/{pid}/live")
async def project_live(pid: str, request: Request):
    """kept open by the editor: an event each time the effect changes on disk or an MCP agent works on it (live.py)"""
    _folder(pid)
    return StreamingResponse(live.stream(pid, request.is_disconnected), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@app.put("/api/projects/{pid}")
def save_project(pid: str, body: SaveProject):
    _folder(pid)
    try:
        return projects.save(pid, title=body.title, manifest=body.manifest.model_dump(exclude_none=True) if body.manifest else None,
                             source=body.source)
    except projects.BadRequest as e:
        _fail(422, str(e))


@app.delete("/api/projects/{pid}", status_code=204)
def delete_project(pid: str):
    _folder(pid)
    projects.delete(pid)
    return Response(status_code=204)


async def _sdk_report(pid: str, args: list[str], stage: str) -> dict:
    _folder(pid)
    try:
        data = await sdk.run(args, timeout=600)
    except sdk.SdkFailed as e:
        _fail(422, e.message)
    if stage == "build":
        rep = projects.report_from_build(pid, data)
    else:
        rep = projects.report_from_check(pid, data, stage)
    if not data.get("ok") and not rep.get("errors"):
        rep["errors"] = [sdk.failed(data)]
    return projects.save_report(pid, rep)


@app.post("/api/projects/{pid}/validate")
async def validate(pid: str):
    return await _sdk_report(pid, ["check", pid], "check")


@app.post("/api/projects/{pid}/build")
async def build(pid: str):
    return await _sdk_report(pid, ["build", pid], "build")


@app.post("/api/projects/{pid}/install")
async def install_on_pedal(pid: str, body: InstallReq):
    """write the last build to a slot of the connected pedal"""
    _folder(pid)
    if not body.yes:
        _fail(409, "Confirme a gravação no pedal.")
    try:
        return await device.install(pid, body.target, body.slot, replace=body.replace, restart=body.restart)
    except device.Occupied as e:
        _fail(409, str(e), [{"field": "slot", "message": str(n)} for n in e.slots])
    except (device.DeviceError, sdk.SdkFailed) as e:
        _fail(422, str(e))


@app.get("/api/projects/{pid}/publication")
def publication_details(pid: str):
    _folder(pid)
    return publication.load(pid)


async def _publication_action(pid, action, *, yes=False, submission=None):
    _folder(pid)
    if action != "status" and not yes:
        _fail(409, "Confirme esta ação de publicação.")
    args = [action, pid]
    if yes:
        args.append("--yes")
    if submission is not None:
        args += ["--submission", submission]
    try:
        data = await sdk.run(args, module="tonefx_studio.publication_manage", timeout=90)
    except sdk.SdkFailed as error:
        _fail(422, error.message)
    if not data.get("ok"):
        _fail(422, sdk.failed(data))
    return data


@app.get("/api/projects/{pid}/publication/status")
async def publication_status(pid: str):
    return await _publication_action(pid, "status")


@app.post("/api/projects/{pid}/publication/withdraw")
async def withdraw_publication(pid: str, body: WithdrawPublication):
    return await _publication_action(pid, "withdraw", yes=body.yes, submission=body.submission)


@app.post("/api/projects/{pid}/publication/unlist")
async def unlist_publication(pid: str, body: PublicationAction):
    return await _publication_action(pid, "unlist", yes=body.yes)


@app.put("/api/projects/{pid}/publication")
def save_publication_details(pid: str, body: PublicationDetails):
    _folder(pid)
    try:
        publication.save(pid, body.model_dump())
    except ValueError as e:
        _fail(422, str(e))
    return publication.load(pid)


@app.post("/api/projects/{pid}/publish")
async def publish(pid: str, body: PublishReq):
    _folder(pid)
    if not body.dry_run and not body.yes:
        _fail(409, "Confirme o envio antes de publicar.")
    try:
        # Validate all optional fields before changing the source or package files.
        publication.validate(body.model_dump())
        if len(" ".join(body.description.split())) < 10:
            raise ValueError("Escreva uma descrição com pelo menos 10 caracteres.")
    except ValueError as e:
        _fail(422, str(e))
    _finite(body.knobs)
    updated = None
    if body.knob_defaults and body.knobs:
        current = projects.get(pid)
        manifest = current["manifest"]
        known = {p["name"] for p in manifest["params"]}
        if body.knobs.keys() - known:
            _fail(422, "Os knobs informados não pertencem a este efeito.")
        changed = any(p["default"] != body.knobs.get(p["name"], p["default"]) for p in manifest["params"])
        if changed:
            if not body.recording:
                _fail(422, "Escolha um trecho na aba Preview para usar os knobs atuais como padrão.")
            try:
                clips.get(body.recording, with_wave=False)
                manifest["params"] = [{**p, "default": body.knobs.get(p["name"], p["default"])} for p in manifest["params"]]
                updated = projects.save(pid, manifest=manifest)
                rendered = await clips.render(pid, body.recording, body.knobs)
                if not rendered.get("ok"):
                    _fail(422, rendered.get("error") or "Não foi possível testar os novos padrões.")
            except (projects.BadRequest, clips.ClipError) as e:
                _fail(422, str(e))
    try:
        publication.save(pid, body.model_dump())
    except ValueError as e:
        _fail(422, str(e))
    args = ["publish", pid, "--channel", body.channel]
    if body.description:
        args += ["--description", body.description]
    if body.price is not None:
        args += ["--price", str(body.price)]
    if body.license is not None:
        args += ["--license", body.license]
    if body.tested_on_device:
        args.append("--tested-on-device")
    if body.dry_run:
        args.append("--dry-run")
    if body.yes:
        args.append("--yes")
    try:
        data = await sdk.run(args, timeout=600, module="tonefx_studio.publication_cli")
    except sdk.SdkFailed as e:
        _fail(422, e.message)
    if not data.get("ok"):
        _fail(422, sdk.failed(data))
    if updated:
        data["project"] = updated
    return data


# ---- test: recordings and renders

@app.get("/api/recordings")
def recordings():
    return clips.list_clips()


@app.post("/api/recordings", status_code=201)
async def add_recording(request: Request, name: str = "", channel: int = 0, source: str = "upload"):
    body = await request.body()
    if source not in ("upload", "mic"):
        _fail(422, "source must be upload or mic")
    try:
        return clips.add(body, name, channel, source)
    except clips.ClipError as e:
        _fail(422, str(e))


@app.get("/api/recordings/{rid}")
def recording(rid: str):
    try:
        return clips.get(rid)
    except clips.ClipError as e:
        raise HTTPException(404, str(e))


@app.get("/api/recordings/{rid}/audio")
def recording_audio(rid: str):
    try:
        path = clips.audio_path(rid)
    except clips.ClipError as e:
        raise HTTPException(404, str(e))
    return FileResponse(path, media_type="audio/flac" if path.suffix == ".flac" else "audio/wav")


@app.delete("/api/recordings/{rid}", status_code=204)
def delete_recording(rid: str):
    try:
        clips.delete(rid)
    except clips.ClipError as e:
        _fail(422, str(e))
    return Response(status_code=204)


@app.post("/api/projects/{pid}/render")
async def render(pid: str, body: RenderReq):
    _folder(pid)
    try:
        clips.get(body.recording, with_wave=False)
    except clips.ClipError:
        _fail(422, "no such recording")
    _finite(body.knobs)
    try:
        return await clips.render(pid, body.recording, body.knobs)
    except clips.ClipError as e:
        return {"ok": False, "error": str(e)}


@app.get("/api/projects/{pid}/renders/{key}/audio")
def render_audio(pid: str, key: str):
    try:
        path = clips.render_path(pid, key)
    except clips.ClipError as e:
        raise HTTPException(404, str(e))
    return FileResponse(path, media_type="audio/mpeg")


# ---- the assistant

@app.get("/api/mcp/desktop-extension")
def mcp_desktop_extension():
    return Response(desktop_bundle.build(HOST, PORT), media_type="application/octet-stream", headers={
        "Content-Disposition": 'attachment; filename="tonefx-studio.mcpb"',
        "Cache-Control": "no-store",
    })

class AiLoginCode(BaseModel):
    code: str


@app.post("/api/ai/login/start")
async def ai_login_start():
    try:
        return await ai_login.LOGIN.start()
    except RuntimeError as e:
        _fail(409, str(e))


@app.get("/api/ai/login")
def ai_login_state():
    return ai_login.LOGIN.as_dict()


@app.post("/api/ai/login/code")
async def ai_login_code(body: AiLoginCode):
    try:
        return await ai_login.LOGIN.submit_code(body.code)
    except RuntimeError as e:
        _fail(409, str(e))


@app.post("/api/ai/login/cancel")
async def ai_login_cancel():
    return await ai_login.LOGIN.cancel()


@app.get("/api/ai/ready")
def ai_ready():
    try:
        ASSISTANT.require_ready()
    except RuntimeError as e:
        _fail(409, str(e))
    return {"ready": True}


@app.post("/api/ai/references", status_code=201)
async def add_reference(request: Request, name: str, kind: Literal["document", "audio"]):
    """the body is the file itself"""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > references.MAX_BYTES:
            _fail(413, "arquivo grande demais (máximo %d MB)" % (references.MAX_BYTES >> 20))
    try:
        return await asyncio.to_thread(references.stage, bytes(data), name, kind)
    except references.BadReference as e:
        _fail(422, str(e))


@app.delete("/api/ai/references/{rid}", status_code=204)
def delete_reference(rid: str):
    references.discard(rid)
    return Response(status_code=204)


async def _start_ai(pid: str, prompt: str | None):
    try:
        run = await ASSISTANT.start(pid, prompt)
    except RuntimeError as e:
        _fail(409, str(e))
    return run


@app.get("/api/projects/{pid}/ai")
def ai_state(pid: str):
    _folder(pid)
    return ASSISTANT.state(pid)


@app.post("/api/projects/{pid}/ai/run")
async def ai_run(pid: str, body: AiReq):
    _folder(pid)
    run = await _start_ai(pid, body.prompt)
    return {"run": run.id, "started": True}


@app.post("/api/projects/{pid}/ai/cancel")
async def ai_cancel(pid: str):
    _folder(pid)
    return {"cancelled": await ASSISTANT.cancel(pid)}


@app.get("/api/projects/{pid}/ai/events")
async def ai_events(pid: str, request: Request, start: int = 0):
    _folder(pid)

    async def stream():
        run = ASSISTANT.runs.get(pid)
        if run is None:
            yield "data: %s\n\n" % json.dumps({"t": "empty"})
            return
        sent = max(0, start)
        while True:
            while sent < len(run.events):
                ev = run.events[sent]
                sent += 1
                yield "data: %s\n\n" % json.dumps(ev, ensure_ascii=False)
                if ev["t"] == "end":
                    return
            if await request.is_disconnected():
                return
            await asyncio.sleep(0.15)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ---- the marketplace sign-in (the SDK's)

@app.get("/api/marketplace/session")
async def marketplace_session():
    return await login.session()


@app.post("/api/marketplace/login/start")
async def marketplace_login_start():
    return await login.start()


@app.get("/api/marketplace/login")
def marketplace_login_state():
    return login.LOGIN.as_dict()


@app.post("/api/marketplace/login/cancel")
async def marketplace_login_cancel():
    return await login.cancel()


@app.post("/api/marketplace/logout")
async def marketplace_logout():
    try:
        return await login.logout()
    except sdk.SdkFailed as e:
        _fail(422, e.message)


_SYNC = asyncio.Lock()


@app.post("/api/marketplace/sync")
async def marketplace_sync(restore: bool = False):
    """the author's listed effects into the library; `restore` also brings back the ones deleted here"""
    async with _SYNC:
        try:
            data = await sdk.run(["--restore"] if restore else [], module="tonefx_studio.publication_sync", timeout=180)
        except sdk.SdkFailed as e:
            _fail(422, e.message)
    if not data.get("ok"):
        _fail(422, sdk.failed(data))
    return data


@app.get("/api/extras")
def extras():
    return [e for e in LOADED]


load_extras(app)
app.mount("/mcp", mcp.server.streamable_http_app())

if (FRONTEND / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(FRONTEND), html=True), name="site")
else:
    @app.get("/{path:path}", include_in_schema=False)
    def no_site(path: str = ""):
        return JSONResponse({"detail": "the page is not built: run npm run build in frontend/"}, status_code=404)
