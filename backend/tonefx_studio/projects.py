"""The library: one effect per folder under the SDK workspace's effects/. The screens get the shape the original studio
used (manifest with knobs, source, last report); the SDK stays the only thing that builds, tests and publishes.

The effect's id is its folder name. Its title, the knobs and the source live in the folder: the title in manifest.json
(under "title"), the knobs in the C source (params.py)."""
import hashlib
import json
import os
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
# the file name alone, as the editor knows it: the compiler prints the whole path (C:\... on Windows)
DIAG = re.compile(r"(?P<file>[^\s:\\/]+\.c):(?P<line>\d+):(?P<col>\d+):\s*(?P<sev>error|warning|note):\s*(?P<msg>.*)")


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


def _write_text(path: Path, text: str) -> None:
    """the same bytes on every system. Windows would turn each \\n into \\r\\n, and the \\r\\n of an imported or pasted source
    into \\r\\r\\n, which reads back as twice the lines"""
    path.write_text(text, encoding="utf-8", newline="\n")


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


# ---- the marketplace: what the last sync saw listed of each effect (publication_sync.py), and what was deleted here since

def _load_home(name: str, kind):
    try:
        data = json.loads((HOME / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return kind()
    return data if isinstance(data, kind) else kind()


def _save_home(name: str, data) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = HOME / (name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, HOME / name)


def load_market() -> dict:
    return {k: v for k, v in _load_home("marketplace.json", dict).items() if isinstance(v, dict)}


def save_market(state: dict) -> None:
    _save_home("marketplace.json", state)


def load_removed() -> set:
    return {x for x in _load_home("marketplace-removed.json", list) if isinstance(x, str)}


def save_removed(pubids: set) -> None:
    _save_home("marketplace-removed.json", sorted(pubids))


def publication_of(pid: str) -> str | None:
    try:
        pubid = json.loads((folder(pid) / "publication.json").read_text(encoding="utf-8"))["id"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pubid if isinstance(pubid, str) else None


def source_sha(pid: str) -> str:
    """of the text the SDK publishes for this effect"""
    from tonefx_vfx.package import source_text
    d = folder(pid)
    return hashlib.sha256(source_text(str(d), _read_manifest(d).get("sources") or ["effect.c"]).encode("utf-8")).hexdigest()


def market_view(pid: str, record: dict | None) -> dict | None:
    if not record or record.get("pubId") != publication_of(pid):
        return None
    try:
        changed = bool(record.get("sha")) and source_sha(pid) != record["sha"]
    except Exception:                                   # a source that cannot be read must not hide the library
        changed = False
    return {"version": record.get("version"), "channel": record.get("channel"), "changed": changed}


# ---- the effect as the screens see it

def manifest_view(pid: str, d: Path) -> dict:
    m = _read_manifest(d)
    src = (d / (m.get("sources") or ["effect.c"])[0]).read_text(encoding="utf-8")
    knobs, unreadable = params.view(src)
    return {"name": m.get("title") or pid, "id": m.get("id", ""), "menu": "", "sources": m.get("sources", ["effect.c"]),
            "cost": "auto", "params": knobs, "params_error": unreadable, "description": m.get("description"),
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
    rows, market = [], load_market()
    for d in effects_dir().iterdir():
        if d.is_dir() and (d / "manifest.json").is_file() and NAME.match(d.name):
            rows.append({**summary(d.name, d), "market": market_view(d.name, market.get(d.name))})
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
        _write_text(src_path, new_text)
    _write_text(d / "manifest.json", json.dumps(m, indent=2, ensure_ascii=False) + "\n")
    return get(pid)


async def create_from(title: str, source: str, fields: dict) -> dict:
    """a new effect with code that already exists (an import); `fields` go into manifest.json, the id is a new one of the SDK"""
    pid = (await create(title, "blank"))["id"]
    d = folder(pid)
    m = _read_manifest(d)
    m.update(fields, template="import", sources=["effect.c"])
    _write_text(d / "effect.c", source)
    _write_text(d / "manifest.json", json.dumps(m, indent=2, ensure_ascii=False) + "\n")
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
        # the knobs live in the C: a list changed in the source sent now wins; otherwise the ones edited on the screen are written
        # into it. No "params" in the manifest means "leave them"
        before, _ = params.view(src_path.read_text(encoding="utf-8"))
        now, unreadable = params.view(text)
        if manifest.get("params") is not None and now == before and manifest["params"] != now:
            if unreadable:
                raise BadRequest("the knobs cannot be changed here: %s" % unreadable)
            try:
                text = params.write(text, manifest["params"])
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
    _write_text(src_path, text)
    _write_text(d / "manifest.json", json.dumps(m, indent=2, ensure_ascii=False) + "\n")
    return get(pid)


def delete(pid: str) -> None:
    d = folder(pid)
    pubid = publication_of(pid)
    if pubid:                                           # the automatic sync does not bring back what was deleted on purpose
        save_removed(load_removed() | {pubid})
    shutil.rmtree(d)
    for sub in ("dist", "build", "build/preview"):
        base = WORKSPACE / sub
        if base.is_dir():
            for f in base.iterdir():
                if f.is_file() and (f.name == pid or f.name.startswith(pid + ".")):
                    f.unlink()
    _report_path(pid).unlink(missing_ok=True)
