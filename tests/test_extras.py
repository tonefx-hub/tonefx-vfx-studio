from fastapi import FastAPI
from fastapi.testclient import TestClient

from tonefx_studio.config import ROOT
from tonefx_studio.extras import load_extras

MARK = {"x-tonefx-studio": "1"}


def test_no_extras_folder_means_no_extra_routes(tmp_path):
    app = FastAPI()
    assert load_extras(app, root=tmp_path / "missing") == []
    assert TestClient(app).get("/api/extras/firmware").status_code == 404


def test_a_broken_extra_does_not_stop_the_others(tmp_path):
    (tmp_path / "a-broken").mkdir()
    (tmp_path / "a-broken" / "extra.py").write_text("raise RuntimeError('boom')\n")
    (tmp_path / "b-good").mkdir()
    (tmp_path / "b-good" / "extra.py").write_text(
        "INFO = {'title': 'Good', 'menu': 'Extras › Good'}\n"
        "def register(app):\n"
        "    @app.get('/api/extras/good')\n"
        "    def good():\n"
        "        return {'ok': True}\n", encoding="utf-8")
    app = FastAPI()
    loaded = load_extras(app, root=tmp_path)
    assert [e["id"] for e in loaded] == ["b-good"]
    assert TestClient(app).get("/api/extras/good").json() == {"ok": True}


def test_firmware_extra_refuses_what_is_not_a_firmware_and_asks_for_the_word(tmp_path, monkeypatch):
    app = FastAPI()
    loaded = load_extras(app, root=ROOT / "extras")
    assert [e["id"] for e in loaded] == ["firmware"]
    c = TestClient(app)
    r = c.get("/api/extras/firmware")
    assert r.status_code == 200 and r.json()["loaded"] is False
    assert r.json()["generate"]["ready"] is False
    bad = c.post("/api/extras/firmware", content=b"not a firmware", headers={"content-type": "application/octet-stream"})
    assert bad.status_code == 422
    no_word = c.post("/api/extras/firmware/flash", json={"confirm": "sim"})
    assert no_word.status_code == 422
    nothing_loaded = c.post("/api/extras/firmware/flash", json={"confirm": "GRAVAR"})
    assert nothing_loaded.status_code == 409
