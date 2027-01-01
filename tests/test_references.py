import io

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from tonefx_studio import ai, app as studio, projects, references
from tonefx_studio.app import app

MARK = {"x-tonefx-studio": "1"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


@pytest.fixture
def client():
    return TestClient(app, base_url="http://127.0.0.1:8160")


@pytest.fixture
def effect(tmp_path, monkeypatch):
    """an effect folder without the SDK"""
    monkeypatch.setattr(projects, "WORKSPACE", tmp_path)
    monkeypatch.setattr(references, "STAGED", tmp_path / "staged")
    d = tmp_path / "effects" / "fx"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text("{}")
    return d


def wav():
    buf = io.BytesIO()
    sf.write(buf, np.zeros((4410, 2), dtype="float32"), 44100, format="WAV")
    return buf.getvalue()


def send(client, name, kind, data):
    return client.post("/api/ai/references", params={"name": name, "kind": kind}, content=data, headers=MARK)


@pytest.mark.parametrize("name,kind,data", [
    ("a.exe", "document", b"x"), ("a.wav", "document", b"x"), ("a.png", "audio", PNG), ("a.pdf", "document", b"not a pdf"),
    ("a.png", "document", b"not an image"), ("a.bmp", "document", b"BM1234"), ("a.txt", "document", b"\xff\xfe\0a"), ("a.txt", "document", b""),
    ("a.wav", "audio", b"RIFFjunk"), ("a.txt", "document", b"a" * ((1 << 20) + 1)),
])
def test_wrong_files_are_refused_and_not_kept(client, effect, name, kind, data):
    assert send(client, name, kind, data).status_code == 422
    assert not references.STAGED.exists() or not list(references.STAGED.iterdir())


def test_creating_attaches_the_files_and_starts_the_assistant(client, effect, monkeypatch):
    async def create(*a, **k):
        return {"id": "fx"}
    started = []

    async def start(pid, prompt):
        started.append(references.of(pid))
    monkeypatch.setattr(studio.projects, "create", create)
    monkeypatch.setattr(studio, "_start_ai", start)
    monkeypatch.setattr(ai.ASSISTANT, "require_ready", lambda: None)
    ids = [send(client, "../../Foto do pedal`$(x).png", "document", PNG).json()["id"], send(client, "som.WAV", "audio", wav()).json()["id"]]
    body = {"title": "x", "template": "blank", "prompt": "a drive", "references": ids}
    assert client.post("/api/projects", json=body, headers=MARK).status_code == 201
    base = "effects/fx/references/"
    assert started == [([base + "1-Foto-do-pedal-x.png"], [base + "2-som.wav"])]
    assert client.post("/api/projects", json=body, headers=MARK).status_code == 201       # may be tried again
    for r in ids:
        assert client.delete("/api/ai/references/" + r, headers=MARK).status_code == 204
    assert client.post("/api/projects", json=body, headers=MARK).status_code == 422
    assert client.post("/api/projects", json={**body, "references": [".."]}, headers=MARK).status_code == 422


@pytest.mark.parametrize("name,data,saved", [
    ("foto.JPEG", b"\xff\xd8\xff\xe0abc", "foto.jpg"), ("a.gif", b"GIF89aabc", "a.gif"), ("a.webp", b"RIFF1234WEBPabc", "a.webp"),
    ("jpeg.png", b"\xff\xd8\xff\xe0abc", "jpeg.jpg"), ("sem-extensao", PNG, "sem-extensao.png"),
])
def test_images_are_saved_with_the_type_they_really_are(effect, name, data, saved):
    files = references.check([references.stage(data, name, "document")["id"]])
    assert files[0].name == saved
    references.attach("fx", files)
    assert references.of("fx")[0] == ["effects/fx/references/1-" + saved]


def test_only_one_audio(effect):
    ids = [references.stage(wav(), "a.wav", "audio")["id"] for _ in range(2)]
    with pytest.raises(references.BadReference):
        references.check(ids)


def test_python_only_with_a_reference_audio_and_when_allowed(effect, monkeypatch):
    monkeypatch.delenv("TONEFX_STUDIO_AI_PYTHON", raising=False)
    run = ai.Run("r1", "fx", "a drive", False)

    def attach(data, name, kind):
        references.attach("fx", references.check([references.stage(data, name, kind)["id"]]))
    python = lambda: [a for a in ai.ASSISTANT._args(run) if a.startswith("Bash(python")]
    assert python() == [] and "eference" not in ai.ASSISTANT._task(run)
    attach(b"more bass", "i.txt", "document")
    assert python() == [] and "1-i.txt" in ai.ASSISTANT._task(run)
    attach(wav(), "s.wav", "audio")
    assert python() == ["Bash(python *)", "Bash(python3 *)"] and "1-s.wav" in ai.ASSISTANT._task(run)
    monkeypatch.setenv("TONEFX_STUDIO_AI_PYTHON", "0")
    assert python() == [] and "turned off" in ai.ASSISTANT._task(run)
