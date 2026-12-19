"""The library: one effect per folder under the SDK workspace's effects/. The screens get the shape the original studio
used (manifest with knobs, source, last report); the SDK stays the only thing that builds, tests and publishes.

The effect's id is its folder name. Its title, the knobs and the source live in the folder: the title in manifest.json
(under "title"), the knobs in the C source (params.py)."""
import json
import re
import shutil
import time
from pathlib import Path

from . import params, sdk
from .config import HOME, WORKSPACE

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")          # the SDK's rule for an effect's folder name
MAX_SOURCE = 256 << 10
MAX_MANIFEST = 64 << 10
REPORTS = HOME / "reports"
DIAG = re.compile(r"(?P<file>[^\s:]+\.c):(?P<line>\d+):(?P<col>\d+):\s*(?P<sev>error|warning|note):\s*(?P<msg>.*)")


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass


def effects_dir() -> Path:
    return WORKSPACE / "effects"


def folder(pid: str) -> Path:
    if not NAME.match(pid or ""):
        raise NotFound(pid)
    d = effects_dir() / pid
    if not (d / "manifest.json").is_file():
        raise NotFound(pid)
    return d


def _read_manifest(d: Path) -> dict:
    return json.loads((d / "manifest.json").read_text(encoding="utf-8"))


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:40].strip("-")
    return s or "efeito"


def _unique(base: str) -> str:
    pid, n = base, 2
    while (effects_dir() / pid).exists():
        suffix = "-%d" % n
        pid, n = base[: 40 - len(suffix)].rstrip("-") + suffix, n + 1
    return pid


# ---- reports: the last check, build or test of each effect, shaped as the screens expect (Report)

def _report_path(pid: str) -> Path:
    return REPORTS / ("%s.json" % pid)


def load_report(pid: str):
    try:
        return json.loads(_report_path(pid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _diagnostics(messages: list[str]) -> list[dict]:
    out = []
    for m in messages:
        for line in str(m).splitlines():
            g = DIAG.search(line)
            if g:
                out.append({"file": g["file"], "line": int(g["line"]), "col": int(g["col"]),
                            "severity": g["sev"], "message": g["msg"]})
    return out


def report_from_build(pid: str, result: dict) -> dict:
    """the SDK's build answer for this effect -> Report"""
    eff = next((e for e in result.get("effects", []) if e.get("effect") == pid), None) or {}
    targets = eff.get("targets", [])
    msgs = [t["message"] for t in targets if not t.get("ok")]
    if eff.get("error"):
        msgs.append(eff["error"])
    ok = bool(eff.get("file"))
    rep = {"ok": ok, "stage": "build", "errors": [] if ok else msgs, "warnings": [], "notes": [],
           "diagnostics": _diagnostics(msgs), "targets": targets, "file": eff.get("file"),
           "finished": int(time.time())}
    return rep


def report_from_check(pid: str, result: dict, stage: str = "check") -> dict:
    eff = next((e for e in result.get("effects", []) if e.get("effect") == pid), None) or {}
    rows = eff.get("checks") or []
    failed = [r for r in rows if not r.get("ok")]
    return {"ok": bool(eff.get("ok", result.get("ok"))) and not failed, "stage": stage,
            "errors": ["%s: %s" % (r.get("name"), r.get("detail")) for r in failed],
            "warnings": [], "notes": [], "diagnostics": [], "checks": rows, "finished": int(time.time())}


def save_report(pid: str, rep: dict) -> dict:
    REPORTS.mkdir(parents=True, exist_ok=True)
    _report_path(pid).write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    return rep


# ---- the effect as the screens see it

def manifest_view(pid: str, d: Path) -> dict:
    m = _read_manifest(d)
    src = (d / (m.get("sources") or ["effect.c"])[0]).read_text(encoding="utf-8")
    return {"name": m.get("title") or pid, "id": m.get("id", ""), "menu": "", "sources": m.get("sources", ["effect.c"]),
            "cost": "auto", "params": params.read(src), "description": m.get("description"),
            "origin": m.get("origin")}


def summary(pid: str, d: Path) -> dict:
    m = _read_manifest(d)
    f = d / "manifest.json"
    rep = load_report(pid)
    return {
        "id": pid, "title": m.get("title") or pid, "name": m.get("title") or pid, "menu": "",
        "template": m.get("template"), "created": int(d.stat().st_ctime), "updated": int(f.stat().st_mtime),
        "build": None if not rep else {"ok": rep["ok"], "stage": rep["stage"], "finished": rep.get("finished", 0)},
        "ai": None, "stale": False, "target": None, "pedals": list((m.get("targets") or {}).keys()),
    }


def list_effects() -> list[dict]:
    if not effects_dir().is_dir():
        return []
    rows = []
    for d in effects_dir().iterdir():
        if d.is_dir() and (d / "manifest.json").is_file() and NAME.match(d.name):
            rows.append(summary(d.name, d))
    return sorted(rows, key=lambda r: r["updated"], reverse=True)


def get(pid: str) -> dict:
    d = folder(pid)
    m = _read_manifest(d)
    src_name = (m.get("sources") or ["effect.c"])[0]
    s = summary(pid, d)
    s.update({
        "manifest": manifest_view(pid, d),
        "source": (d / src_name).read_text(encoding="utf-8"),
        "report": load_report(pid),
        "history": [],
    })
    return s


async def create(title: str, template: str, pedal: str | None = None, block: str | None = None) -> dict:
    """a new effect from an SDK template; the title, the template and the id are kept in manifest.json.
    `pedal` (a target id) limits the effect to that pedal; `block` (a C enum name, e.g. DRIVE) is the slot it goes into."""
    pid = _unique(_slug(title))
    data = await sdk.run(["new", pid, "--template", template or "blank"], cwd=str(WORKSPACE), timeout=120)
    if not data.get("ok"):
        raise BadRequest(sdk.failed(data))
    d = folder(pid)
    m = _read_manifest(d)
    m["title"] = (title or pid).strip()[:80]
    m["template"] = template or "blank"
    if pedal:
        m["targets"] = {pedal: {}}
    if block:
        src_path = d / "effect.c"
        text = src_path.read_text(encoding="utf-8")
        new_text, n = re.subn(r"\.block\s*=\s*VFX_[A-Z_0-9]+", ".block = VFX_%s" % block, text, count=1)
        if n != 1:
            raise BadRequest("the template has no .block to set")
        src_path.write_text(new_text, encoding="utf-8")
    (d / "manifest.json").write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return get(pid)


def save(pid: str, *, title: str | None = None, manifest: dict | None = None, source: str | None = None) -> dict:
    d = folder(pid)
    m = _read_manifest(d)
    src_name = (m.get("sources") or ["effect.c"])[0]
    src_path = d / src_name
    if source is not None:
        if len(source.encode("utf-8")) > MAX_SOURCE:
            raise BadRequest("the source is larger than %d KB" % (MAX_SOURCE >> 10))
    text = source if source is not None else src_path.read_text(encoding="utf-8")
    if manifest is not None:
        try:
            text = params.write(text, manifest.get("params") or [])
        except params.ParamError as e:
            raise BadRequest(str(e))
        if manifest.get("description") is not None:
            m["description"] = manifest["description"]
        if manifest.get("origin") is not None:
            m["origin"] = manifest["origin"]
    if title is not None and title.strip():
        m["title"] = title.strip()[:80]
    if len(json.dumps(m).encode("utf-8")) > MAX_MANIFEST:
        raise BadRequest("the manifest is too large")
    src_path.write_text(text, encoding="utf-8")
    (d / "manifest.json").write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return get(pid)


def delete(pid: str) -> None:
    d = folder(pid)
    shutil.rmtree(d)
    for sub in ("dist", "build", "build/preview"):
        base = WORKSPACE / sub
        if base.is_dir():
            for f in base.iterdir():
                if f.is_file() and (f.name == pid or f.name.startswith(pid + ".")):
                    f.unlink()
    _report_path(pid).unlink(missing_ok=True)
