import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from tonefx_studio import projects
from tonefx_studio.app import app

MARK = {"x-tonefx-studio": "1"}
# the manifest the original studio exports
V1 = {"name": "Zip Drive", "category": "Overdrive", "menu": "DST", "target": "gp150", "id": "0x03000f04", "cost": "auto",
      "params": [{"name": "Drive", "min": 0, "max": 100, "step": 1, "default": 50, "f3": 21}], "sources": ["effect.c"],
      "description": {"pt": "Um drive"}}


@pytest.fixture
def client():
    return TestClient(app, base_url="http://127.0.0.1:8160")


@pytest.fixture
def source(client):
    p = client.post("/api/projects", json={"title": "Zip origin", "template": "drive"}, headers=MARK).json()
    yield p["source"]
    client.delete(f"/api/projects/{p['id']}", headers=MARK)


def zipped(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, json.dumps(data) if isinstance(data, dict) else data)
    return buf.getvalue()


def send(client, data, query=""):
    return client.post("/api/projects/import" + query, content=data, headers=MARK)


def test_import_of_an_original_studio_project_builds(client, source):
    data = zipped({"effect.c": source, "manifest.json": V1, "preview.mp3": b"x",
                   "fxstudio.json": {"format": "fx-studio-project", "version": 1, "title": "Meu Drive"}})
    a, b = send(client, data), send(client, data)
    assert a.status_code == b.status_code == 201, a.text
    a, b = a.json(), b.json()
    assert a["title"] == "Meu Drive" and a["source"] == source and a["id"] != b["id"]
    assert [p["name"] for p in a["manifest"]["params"]] == ["Drive", "Tone", "Level"]        # the C says the knobs
    m = json.loads((projects.folder(a["id"]) / "manifest.json").read_text(encoding="utf-8"))
    assert m["manifest"] == 2 and m["targets"] == {"gp150": {}} and m["description"] == {"pt": "Um drive"}
    assert len({m["id"], b["manifest"]["id"], V1["id"]}) == 3
    assert sorted(f.name for f in projects.folder(a["id"]).iterdir()) == ["effect.c", "manifest.json"]
    built = client.post(f"/api/projects/{a['id']}/build", headers=MARK).json()
    assert built["ok"] is True, built


def test_import_of_a_zipped_sdk_folder(client, source):
    m = {"manifest": 2, "id": "0x7F000001", "name": "Outro", "sources": ["../../my.c"],
         "targets": {"gp150": {"id": "0x7F000002", "blocks": ["drive"]}, "future": {}}}
    r = send(client, zipped({"my-fx/my.c": source, "my-fx/manifest.json": m}), "?title=Pasta")
    assert r.status_code == 201, r.text
    d = projects.folder(r.json()["id"])
    saved = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    assert r.json()["title"] == "Pasta" and saved["name"] == "Outro"
    assert saved["sources"] == ["effect.c"] and saved["targets"] == {"gp150": {"blocks": ["drive"]}}
    assert saved["id"] not in ("0x7F000001", "0x7F000002")


def test_bad_zips_are_refused_and_leave_nothing(client, source):
    before = {p["id"] for p in client.get("/api/projects").json()}
    good = {"effect.c": source, "manifest.json": V1}
    cases = [
        (b"not a zip", "não é um arquivo .zip"),
        (b"0" * ((8 << 20) + 1), "grande demais"),
        (zipped({"effect.c": source}), "falta manifest.json"),
        (zipped({"manifest.json": V1}), "falta o código"),
        (zipped({**good, "manifest.json": "{"}), "JSON válido"),
        (zipped({**good, "manifest.json": "[]"}), "objeto JSON"),
        (zipped({**good, "effect.c": b"\xff\xfe"}), "UTF-8"),
        (zipped({**good, "effect.c": "x" * (projects.MAX_SOURCE + 1)}), "grande demais"),
        (zipped({**good, "effect.c": '#include "gp150_module.h"\n'}), "interface antiga"),
        (zipped({**good, "manifest.json": {**V1, "target": "unknown"}}), "não compila para o pedal"),
        (zipped({**good, "manifest.json": {**V1, "sources": ["a.c", "b.c"]}}), "único arquivo"),
        (zipped({"a/manifest.json": V1, "a/effect.c": source, "b/manifest.json": V1}), "mais de um efeito"),
        (zipped({"fxstudio.json": {"format": "fx-studio-binary-package"}, "a/manifest.json": {}}), "módulos binários"),
    ]
    for data, message in cases:
        r = send(client, data)
        assert r.status_code == 422 and message in r.json()["detail"]["message"], (message, r.text)
    assert {p["id"] for p in client.get("/api/projects").json()} == before
    assert client.post("/api/projects/import", content=zipped(good)).status_code == 403
