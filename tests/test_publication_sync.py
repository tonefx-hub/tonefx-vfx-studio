import io
import json
import urllib.error
import urllib.parse
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tonefx_studio import projects, publication_sync
from tonefx_studio.app import app

MARK = {"x-tonefx-studio": "1"}
CODE = '#include "vfx_effect.h"\n/* v%d */\nVFX_EFFECT = { .name = "Meu Drive" };\n'
ID = "meu-drive-aaaaaa"


class Firebase:
    s = SimpleNamespace(storage="https://storage.example/o")

    def __init__(self):
        self.effects, self.subs, self.files, self.fetched = [], [], {}, []

    def query(self, collection, **equal):
        rows = {"effects": self.effects, "submissions": self.subs}[collection]
        return [dict(r) for r in rows if all(r.get(k) == v for k, v in equal.items())]

    def call(self, url, scheme=None, raw=False):
        path = urllib.parse.unquote(url[len(self.s.storage) + 1:].split("?")[0])
        self.fetched.append(path)
        if path not in self.files:
            raise urllib.error.HTTPError(url, 404, "missing", {}, io.BytesIO())
        return self.files[path]

    def list(self, version, pubid=ID, **more):
        self.effects = [e for e in self.effects if e["id"] != pubid]
        self.effects.append({"id": pubid, "authorId": "me", "channel": "community", "name": "Meu Drive", "version": version,
                             "fxid": "0x7f000001", "slot": "DST", "target": "gp150", "targets": ["gp150", "other"], "price": 5,
                             "description": "Um drive meu", "openSource": False, "files": {"source": "private.c"}, **more})
        self.files["community/me/%s/v%d/private.c" % (pubid, version)] = (CODE % version).encode()


@pytest.fixture
def market(tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "WORKSPACE", tmp_path / "workspace")
    monkeypatch.setattr(projects, "HOME", tmp_path)
    monkeypatch.setattr(projects, "REPORTS", tmp_path / "reports")
    fb = Firebase()
    fb.list(1)
    return fb, lambda **k: publication_sync.sync(session=SimpleNamespace(fb=fb, owner="me"), **k)


def only():
    (row,) = projects.list_effects()
    return row, projects.folder(row["id"])


def test_downloads_what_is_missing_once(market):
    fb, sync = market
    fb.effects.append({**fb.effects[0], "id": "someone-else", "authorId": "other"})
    assert sync()["added"] == ["Meu Drive"]
    row, folder = only()
    assert row["title"] == "Meu Drive" and row["market"] == {"version": 1, "channel": "community", "changed": False}
    assert (folder / "effect.c").read_text() == CODE % 1
    m = json.loads((folder / "manifest.json").read_text())
    assert m["id"] == "0x7f000001" and m["targets"] == {"gp150": {}} and m["sources"] == ["effect.c"]
    assert projects.publication_of(row["id"]) == ID
    assert json.loads((folder / "publish.json").read_text())["price"] == 5
    assert [p.name for p in projects.effects_dir().iterdir()] == [row["id"]]
    fb.fetched.clear()
    again = sync()
    assert not again["added"] and not again["updated"] and not fb.fetched
    only()


def test_new_version_replaces_only_untouched_code(market):
    fb, sync = market
    sync()
    fb.list(2)
    assert sync()["updated"] == ["Meu Drive"]
    row, folder = only()
    assert (folder / "effect.c").read_text() == CODE % 2 and row["market"]["version"] == 2

    (folder / "effect.c").write_text("/* mine */")
    assert only()[0]["market"]["changed"] is True
    fb.list(3)
    assert sync()["kept"] == ["Meu Drive"]
    fb.list(4)
    assert sync()["kept"] == ["Meu Drive"]
    assert (folder / "effect.c").read_text() == "/* mine */"


def test_first_sync_never_overwrites_an_effect_already_here(market):
    fb, sync = market
    folder = projects.effects_dir() / "here"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text('{"manifest": 2, "sources": ["effect.c"], "targets": {}}')
    (folder / "publication.json").write_text(json.dumps({"id": ID}))
    (folder / "effect.c").write_text("/* mine */")
    assert sync()["kept"] == ["Meu Drive"]
    row, _ = only()
    assert row["market"]["changed"] is True and (folder / "effect.c").read_text() == "/* mine */"


def test_deleted_effect_returns_only_when_asked(market):
    fb, sync = market
    sync()
    projects.delete(only()[0]["id"])
    assert sync()["removed"] == 1 and projects.list_effects() == []
    assert sync(restore=True)["added"] == ["Meu Drive"]
    assert projects.load_removed() == set()


def test_private_verified_source_comes_from_the_approved_submission(market):
    fb, sync = market
    fb.effects.clear()
    fb.list(1, channel=None, files={})
    fb.subs = [{"id": ID + ".v1", "pubId": ID, "authorId": "me", "version": 1, "status": "approved"}]
    fb.files = {"submissions/me/%s.v1/effect.c" % ID: (CODE % 1).encode()}
    assert sync()["added"] == ["Meu Drive"]
    assert only()[0]["market"]["channel"] == "verified"


def test_one_failure_does_not_stop_the_others_and_is_retried(market):
    fb, sync = market
    fb.list(1, pubid="old-one", name="Antigo")
    fb.files["community/me/old-one/v1/private.c"] = b'#include "gp150_module.h"\n'
    fb.list(1, pubid="evil-one", name="Nomes")
    fb.files["community/me/evil-one/v1/private.c"] = b"/* ==== ../x.c ==== */\nx\n"
    r = sync()
    assert r["added"] == ["Meu Drive"] and {f["name"] for f in r["failed"]} == {"Antigo", "Nomes"}
    only()
    fb.files["community/me/old-one/v1/private.c"] = (CODE % 1).encode()
    assert sync()["added"] == ["Antigo"]


def test_taken_off_the_shelf_keeps_the_local_effect(market):
    fb, sync = market
    sync()
    fb.effects.clear()
    sync()
    assert only()[0]["market"] is None


def test_api_runs_the_worker(monkeypatch):
    calls = []

    async def run(args, **kwargs):
        calls.append((args, kwargs["module"]))
        return {"ok": True, "signed_in": False}
    monkeypatch.setattr("tonefx_studio.app.sdk.run", run)
    client = TestClient(app, base_url="http://127.0.0.1:8160")
    assert client.post("/api/marketplace/sync").status_code == 403
    assert client.post("/api/marketplace/sync", headers=MARK).json()["signed_in"] is False
    client.post("/api/marketplace/sync?restore=true", headers=MARK)
    assert calls == [([], "tonefx_studio.publication_sync"), (["--restore"], "tonefx_studio.publication_sync")]
