"""The recordings the test screen plays: the SDK's own guitar clips (built in) and WAVs the person adds, at the SDK's
48 kHz. Renders are the SDK's preview: the effect with its knobs over one of them, written as MP3."""
import json
import re
import shutil
import time
import uuid
from pathlib import Path

from . import projects, sdk
from .config import HOME, WORKSPACE

BUILTIN = ["cream", "lunar", "metalcore", "pluck", "stroke"]
RATE = 48000
DIR = HOME / "recordings"
RENDERS = HOME / "renders"
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
MAX_UPLOAD = 60 << 20


class ClipError(Exception):
    pass


def _sdk_audio() -> Path:
    import importlib.util
    spec = importlib.util.find_spec("tonefx_vfx")
    base = Path(spec.origin).resolve().parent if spec and spec.origin else Path(".")
    for cand in (base / "audio", base.parent / "audio", base.parent.parent / "audio"):
        if cand.is_dir():
            return cand
    return base / "audio"


def _stats(samples) -> dict:
    import numpy
    peak = float(numpy.max(numpy.abs(samples))) if samples.size else 0.0
    rms = float(numpy.sqrt(numpy.mean(samples ** 2))) if samples.size else 0.0
    db = lambda v: round(20 * float(numpy.log10(v)), 1) if v > 0 else None
    return {"peak": round(peak, 4), "peak_db": db(peak), "rms_db": db(rms),
            "clipped": int(numpy.sum(numpy.abs(samples) >= 0.999))}


def _waveform(samples, points: int = 240) -> list:
    import numpy
    if samples.size == 0:
        return []
    chunks = numpy.array_split(samples, points)
    return [[round(float(c.min()), 3), round(float(c.max()), 3)] for c in chunks if c.size]


def _read(path: Path):
    import soundfile
    x, rate = soundfile.read(str(path), dtype="float32", always_2d=True)
    return x, rate


def describe(rid: str, name: str, source: str, path: Path, alias: str | None, created: float,
             channel: int | None = None, note: str | None = None, with_wave: bool = False) -> dict:
    """one recording as the test screen lists it (the audio is read only for its length, levels and wave)"""
    row = {"id": rid, "name": name, "source": source, "channel": channel, "seconds": 0.0, "created": int(created),
           "stats": {"peak": 0, "peak_db": None, "rms_db": None, "clipped": 0}, "note": note, "alias": alias}
    try:
        x, rate = _read(path)
        mono = x[:, 0]
        row["seconds"] = round(len(mono) / rate, 3)
        row["stats"] = _stats(mono)
        if with_wave:
            row["waveform"] = _waveform(mono)
    except Exception as e:                  # soundfile or numpy missing, or a file it cannot read
        row["note"] = note or ("não foi possível ler o áudio: %s" % e)
    return row


def list_clips() -> list[dict]:
    out = []
    for name in BUILTIN:
        p = _sdk_audio() / (name + ".flac")
        if p.is_file():
            out.append(describe("clip-" + name, name.title(), "example", p, "tone3000:guitar:" + name.title(),
                                p.stat().st_mtime))
    out += own_recordings()
    return out


def own_recordings() -> list[dict]:
    if not DIR.is_dir():
        return []
    rows = []
    for meta in sorted(DIR.glob("*.json")):
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
        except ValueError:
            continue
        wav = DIR / (m["id"] + ".wav")
        if wav.is_file():
            rows.append(describe(m["id"], m["name"], m.get("source", "upload"), wav, None, m["created"],
                                 channel=m.get("channel"), note=m.get("note")))
    return rows


def get(rid: str, with_wave: bool = True) -> dict:
    if rid.startswith("clip-") and rid[5:] in BUILTIN:
        p = _sdk_audio() / (rid[5:] + ".flac")
        return describe(rid, rid[5:].title(), "example", p, "tone3000:guitar:" + rid[5:].title(), p.stat().st_mtime,
                        with_wave=with_wave)
    if not ID.match(rid):
        raise ClipError("no such recording")
    meta = DIR / (rid + ".json")
    if not meta.is_file():
        raise ClipError("no such recording")
    for row in own_recordings():
        if row["id"] == rid:
            if with_wave:
                row = describe(rid, row["name"], row["source"], DIR / (rid + ".wav"), None, row["created"],
                               channel=row["channel"], note=row["note"], with_wave=True)
            return row
    raise ClipError("no such recording")


def audio_path(rid: str) -> Path:
    if rid.startswith("clip-") and rid[5:] in BUILTIN:
        return _sdk_audio() / (rid[5:] + ".flac")
    if not ID.match(rid) or not (DIR / (rid + ".wav")).is_file():
        raise ClipError("no such recording")
    return DIR / (rid + ".wav")


def add(wav: bytes, name: str, channel: int | None, source: str) -> dict:
    if len(wav) > MAX_UPLOAD:
        raise ClipError("the recording is larger than %d MB" % (MAX_UPLOAD >> 20))
    DIR.mkdir(parents=True, exist_ok=True)
    rid = "rec-" + uuid.uuid4().hex[:12]
    tmp = DIR / (rid + ".upload")
    tmp.write_bytes(wav)
    try:
        import soundfile
        info = soundfile.info(str(tmp))
    except Exception:
        tmp.unlink(missing_ok=True)
        raise ClipError("the file is not a WAV the studio can read")
    if info.samplerate != RATE:
        tmp.unlink(missing_ok=True)
        raise ClipError("%d Hz: the clip must be %d Hz (48 kHz)" % (info.samplerate, RATE))
    tmp.replace(DIR / (rid + ".wav"))
    created = time.time()
    (DIR / (rid + ".json")).write_text(json.dumps({"id": rid, "name": (name or "gravação")[:60], "source": source,
                                                   "channel": channel, "created": created}), encoding="utf-8")
    return get(rid, with_wave=True)


def delete(rid: str) -> None:
    if rid.startswith("clip-") or not ID.match(rid):
        raise ClipError("the built-in clips cannot be removed")
    for p in (DIR / (rid + ".wav"), DIR / (rid + ".json")):
        p.unlink(missing_ok=True)


async def render(pid: str, recording: str, knobs: dict[str, float]) -> dict:
    d = projects.folder(pid)
    clip = recording[5:] if recording.startswith("clip-") and recording[5:] in BUILTIN else str(audio_path(recording))
    args = ["preview", pid, "--clip", clip]
    # Newer SDKs can render longer clips; the pinned SDK still uses its default duration.
    from tonefx_vfx.cli import parser
    _, unsupported = parser().parse_known_args(["preview", pid, "--seconds", "240"])
    if not unsupported:
        args += ["--seconds", "240"]
    for k, v in knobs.items():
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_ ]{0,40}$", k):
            raise ClipError("bad knob name %r" % k)
        args += ["--set", "%s=%s" % (k, repr(float(v)))]
    data = await sdk.run(args, cwd=str(WORKSPACE), timeout=600)
    if not data.get("ok"):
        return {"ok": False, "error": sdk.failed(data)}
    key = uuid.uuid4().hex[:12]
    RENDERS.mkdir(parents=True, exist_ok=True)
    mp3 = RENDERS / (pid + "-" + key + ".mp3")
    shutil.copyfile(data["mp3"], mp3)
    prev = data.get("info", {}).get("preview", {})
    wave = []
    stats = None
    try:
        x, rate = _read(mp3)
        stats = _stats(x[:, 0])
        wave = _waveform(x[:, 0])
    except Exception:
        pass
    return {"ok": True, "id": pid + "-" + key, "seconds": prev.get("seconds", 0), "knobs": knobs,
            "stats": stats, "waveform": wave, "cached": False, "rebuilt": True}


def render_path(pid: str, key: str) -> Path:
    if not re.match(r"^[a-z0-9-]+$", key):
        raise ClipError("no such render")
    p = RENDERS / (key + ".mp3")
    if not p.is_file() or not key.startswith(pid + "-"):
        raise ClipError("no such render")
    return p
