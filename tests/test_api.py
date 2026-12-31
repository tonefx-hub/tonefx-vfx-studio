import asyncio
import io
import json

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from tonefx_studio import ai, clips, params
from tonefx_studio.app import app

MARK = {"x-tonefx-studio": "1"}


@pytest.fixture
def client():
    return TestClient(app, base_url="http://127.0.0.1:8160")


@pytest.mark.parametrize("available,signed_in,message", [
    (False, False, "not installed"),
    (True, False, "not signed in"),
    (True, True, None),
])
def test_ai_readiness_before_creation(client, monkeypatch, available, signed_in, message):
    monkeypatch.setattr(ai.ASSISTANT, "available", lambda: available)
    monkeypatch.setattr(ai.ASSISTANT, "signed_in", lambda: signed_in)
    response = client.get("/api/ai/ready")
    if message is None:
        assert response.status_code == 200
        assert response.json() == {"ready": True}
        return
    assert response.status_code == 409
    assert message in response.json()["detail"]["message"]

    async def unexpected_creation(*args, **kwargs):
        pytest.fail("an unavailable assistant must not create a project")

    monkeypatch.setattr("tonefx_studio.app.projects.create", unexpected_creation)
    response = client.post("/api/projects", json={
        "title": "AI without access", "template": "blank", "prompt": "A soft drive",
    }, headers=MARK)
    assert response.status_code == 409
    assert message in response.json()["detail"]["message"]


def wav(rate=48000, seconds=0.5):
    buf = io.BytesIO()
    t = np.arange(int(rate * seconds)) / rate
    sf.write(buf, (0.2 * np.sin(2 * np.pi * 220 * t)).astype("float32"), rate, format="WAV")
    return buf.getvalue()


def test_health_templates_and_sdk_headers(client):
    assert client.get("/api/health").json()["ok"] is True
    assert [t["id"] for t in client.get("/api/templates").json()][:2] == ["blank", "gain"]
    headers = client.get("/api/sdk").json()["files"]
    assert "vfx_effect.h" in headers


def test_refuses_other_hosts_cross_site_and_missing_marker():
    other = TestClient(app, base_url="http://example.com")
    assert other.get("/api/health").status_code == 403
    assert client_for_local().post("/api/projects", json={"title": "x", "template": "blank"}).status_code == 403
    cross = client_for_local().post("/api/projects", json={"title": "x", "template": "blank"},
                                    headers={**MARK, "origin": "http://evil.example"})
    assert cross.status_code == 403


def client_for_local():
    return TestClient(app, base_url="http://127.0.0.1:8160")


def test_effect_lifecycle_params_build_render_delete(client):
    r = client.post("/api/projects", json={"title": "Lifecycle Drive", "template": "drive"}, headers=MARK)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    p = client.get(f"/api/projects/{pid}").json()
    assert [x["name"] for x in p["manifest"]["params"]] == ["Drive", "Tone", "Level"]
    assert p["manifest"]["params"][2]["unit"] == "DB"

    # a knob change is written back into the C block, and read again the same way
    m = p["manifest"]
    m["params"][0]["default"] = 55
    saved = client.put(f"/api/projects/{pid}", json={"manifest": m}, headers=MARK)
    assert saved.status_code == 200, saved.text
    assert saved.json()["manifest"]["params"][0]["default"] == 55

    bad = client.put(f"/api/projects/{pid}", json={"manifest": {**m, "params": [{**m["params"][0], "default": 500}]}}, headers=MARK)
    assert bad.status_code == 422

    built = client.post(f"/api/projects/{pid}/build", headers=MARK).json()
    assert built["ok"] is True and built["stage"] == "build"
    assert client.post(f"/api/projects/{pid}/validate", headers=MARK).json()["ok"] is True

    rendered = client.post(f"/api/projects/{pid}/render", json={"recording": "clip-cream", "knobs": {"Drive": 60}, "tail": 0}, headers=MARK).json()
    assert rendered["ok"] is True, rendered
    dry = client.get("/api/recordings/clip-cream").json()
    assert dry["seconds"] > 30  # regression: this clip used to be cut off by the SDK's default preview limit
    assert rendered["seconds"] >= dry["seconds"]
    assert rendered["seconds"] <= dry["seconds"] + 3.1  # the SDK adds the effect's tail
    audio = client.get(f"/api/projects/{pid}/renders/{rendered['id']}/audio")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg"

    assert client.delete(f"/api/projects/{pid}", headers=MARK).status_code == 204
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_bad_names_are_not_found(client):
    assert client.get("/api/projects/..%2Fetc").status_code == 404
    assert client.get("/api/projects/Upper").status_code == 404


def test_recordings_need_48k_and_built_ins_stay(client):
    assert client.post("/api/recordings?name=x&source=upload", content=wav(44100), headers={**MARK, "content-type": "audio/wav"}).status_code == 422
    ok = client.post("/api/recordings?name=mine&source=upload&channel=1", content=wav(), headers={**MARK, "content-type": "audio/wav"})
    assert ok.status_code == 201, ok.text
    rid = ok.json()["id"]
    assert client.delete(f"/api/recordings/{rid}", headers=MARK).status_code == 204
    assert client.delete("/api/recordings/clip-cream", headers=MARK).status_code == 422
    assert any(r["id"] == "clip-cream" for r in client.get("/api/recordings").json())


def test_params_block_round_trip():
    src = '''static const struct vfx_param params[] = {
    { .name = "Mix", .min = 0.0f, .max = 100.0f, .step = 1.0f, .def = 30.0f, .unit = VFX_PERCENT },
    { .name = "Mode", .min = 0.0f, .max = 1.0f, .step = 1.0f, .def = 0.0f, .unit = VFX_NONE, .options = "Soft\\0Hard\\0" },
};
'''
    p = params.read(src)
    assert p[1]["options"] == ["Soft", "Hard"]
    again = params.read(params.write(src, p))
    assert again == p


def test_every_sdk_template_opens_and_keeps_its_flags():
    from importlib.resources import files
    from pathlib import Path
    sources = sorted(Path(str(files("tonefx_vfx"))).glob("templates/*/effect.c"))
    assert any(s.parent.name == "delay" for s in sources)
    for path in sources:
        src = path.read_text(encoding="utf-8")
        p = params.read(src)
        assert p and params.write(src, p) == src, path                      # nothing edited: the very same text
        p[0]["default"] = p[0]["min"]
        out = params.write(src, p)
        assert params.read(out) == p and out.count("VFX_") == src.count("VFX_"), path


def test_knobs_are_edited_from_either_side(client):
    pid = client.post("/api/projects", json={"title": "Two sides", "template": "delay"}, headers=MARK).json()["id"]
    url = f"/api/projects/{pid}"
    try:
        p = client.get(url).json()
        m = p["manifest"]
        time = next(k for k in m["params"] if k["name"] == "Time")
        assert (time["min"], time["max"]) == (10, 900)                      # MIN_MS and MAX_MS in the C
        time["default"] = 450
        saved = client.put(url, json={"manifest": m}, headers=MARK).json()
        assert ".max = MAX_MS" in saved["source"] and "VFX_BUFFER_LIMITED" in saved["source"] and ".def = 450" in saved["source"]
        # a manifest that says nothing about the knobs leaves them
        kept = client.put(url, json={"manifest": {"description": {"pt": "x"}}}, headers=MARK).json()
        assert kept["source"] == saved["source"] and len(kept["manifest"]["params"]) == len(m["params"])
        # the list changed in the source wins over the older one the screen still had
        src = saved["source"].replace(".def = 450", ".def = 600")
        both = client.put(url, json={"source": src, "manifest": m}, headers=MARK).json()
        assert both["source"] == src and next(k for k in both["manifest"]["params"] if k["name"] == "Time")["default"] == 600
        # code half typed is saved and opened; only the knobs wait
        half = client.put(url, json={"source": src.replace(".def = 600", ".def = ")}, headers=MARK)
        assert half.status_code == 200 and half.json()["manifest"]["params_error"]
        assert client.get(url).status_code == 200
        assert client.put(url, json={"manifest": m}, headers=MARK).status_code == 422
    finally:
        client.delete(url, headers=MARK)


def test_assistant_stream_becomes_the_screens_events():
    run = ai.Run("r-test", "soft-drive", "make it softer", followup=False)
    names, cmds = {}, {}
    lines = [
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Vou escrever."}]}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Write",
                                                      "input": {"file_path": "/x/effect.c", "content": "int a;\n"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "Bash",
                                                      "input": {"command": "vfx-sdk build soft-drive --json"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "is_error": True,
                                                  "content": json.dumps({"ok": False, "effects": [{"effect": "soft-drive", "file": None, "targets": [
                                                      {"target": "gp150", "ok": False,
                                                       "message": "effect.c:4:9: error: expected ';'"}]}]})}]}},
    ]

    async def feed():
        for ln in lines:
            await ai.Assistant()._line(run, json.dumps(ln), names, cmds)

    asyncio.run(feed())
    kinds = [e["t"] for e in run.events]
    assert kinds == ["text", "tool_start", "code_start", "code", "tool_call", "tool_result",
                     "tool_start", "tool_call", "tool_result", "build"], kinds
    build = run.events[-1]
    assert build["ok"] is False and build["stage"] == "build"
    assert build["diagnostics"][0]["line"] == 4 and build["diagnostics"][0]["message"] == "expected ';'"
    assert run.last_report["ok"] is False


def test_lan_mode_needs_the_token(monkeypatch):
    monkeypatch.setenv("TONEFX_STUDIO_LAN_TOKEN", "segredo-de-teste")
    phone = TestClient(app, base_url="http://192.168.0.31:8160")
    assert phone.get("/api/health").status_code == 403                       # no token
    assert phone.get("/api/health?k=errado").status_code == 403              # wrong token
    public = TestClient(app, base_url="http://8.8.8.8:8160")
    assert public.get("/api/health?k=segredo-de-teste").status_code == 403   # a public address is never let in
    ok = phone.get("/api/health?k=segredo-de-teste")
    assert ok.status_code == 200
    assert "tfx_k=segredo-de-teste" in ok.headers.get("set-cookie", "")       # the link's token becomes a cookie
    assert phone.get("/api/health").status_code == 200                       # the cookie is enough afterwards
    # a state change from the phone still needs the marker header and a same-network origin
    assert phone.post("/api/projects", json={"title": "x", "template": "blank"}).status_code == 403
    assert phone.post("/api/projects", json={"title": "x", "template": "blank"},
                      headers={**MARK, "origin": "http://8.8.8.8"}).status_code == 403


def test_without_lan_mode_other_hosts_stay_refused(monkeypatch):
    monkeypatch.delenv("TONEFX_STUDIO_LAN_TOKEN", raising=False)
    phone = TestClient(app, base_url="http://192.168.0.31:8160")
    assert phone.get("/api/health?k=qualquer").status_code == 403


def test_pedals_come_from_the_sdk_and_an_effect_takes_its_slot(client):
    pedals = client.get("/api/pedals").json()
    gp = next(p for p in pedals if p["id"] == "gp150")
    assert {"DRIVE", "DELAY", "GATE"} <= {b["block"] for b in gp["blocks"]}
    assert next(b for b in gp["blocks"] if b["block"] == "DRIVE")["menu"] == "DST"
    # a slot the pedal does not have is refused
    refused = client.post("/api/projects", json={"title": "Sem slot", "template": "blank", "pedal": "pocketmaster", "block": "REVERB"}, headers=MARK)
    assert refused.status_code == 422
    r = client.post("/api/projects", json={"title": "Slot do drive", "template": "blank", "pedal": "gp150", "block": "DRIVE"}, headers=MARK)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    src = client.get(f"/api/projects/{pid}").json()["source"]
    assert ".block = VFX_DRIVE" in src
    assert client.post(f"/api/projects/{pid}/build", headers=MARK).json()["ok"] is True
    client.delete(f"/api/projects/{pid}", headers=MARK)


def test_marketplace_logout_reports_what_the_sdk_did(client, monkeypatch):
    answer = {"ok": True, "removed": True}

    async def run(args, **kwargs):
        assert args == ["logout"]
        return answer
    monkeypatch.setattr("tonefx_studio.login.sdk.run", run)
    assert client.post("/api/marketplace/logout", headers=MARK).json() == {"removed": True}
    answer = {"ok": False, "error": "could not remove the sign-in"}
    refused = client.post("/api/marketplace/logout", headers=MARK)
    assert refused.status_code == 422 and refused.json()["detail"]["message"] == "could not remove the sign-in"
