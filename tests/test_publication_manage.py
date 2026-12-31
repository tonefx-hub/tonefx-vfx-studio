import copy
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tonefx_studio import projects, publication_manage as manage, publication_cli
from tonefx_studio.app import app

MARK = {"x-tonefx-studio": "1"}
PUBID = "managed-publication"


class Firebase:
    docs = "projects/test/databases/(default)/documents"
    s = SimpleNamespace(firestore="https://firestore.example/v1/")
    def __init__(self):
        self.documents = {
            "effects/" + PUBID: {"id": PUBID, "authorId": "owner", "channel": "community", "version": 3,
                "name": "Managed effect", "price": 20, "promoPrice": 10, "target": "gp150", "updatedAt": "2026-12-20T12:00:00Z"},
            "owners/" + PUBID: {"authorId": "owner", "channel": "community", "createdAt": "original"},
            "fxids/dst-00007001": {"pubId": PUBID},
            "community/owner": {"effects": [PUBID, "another-effect"], "last": PUBID},
            "quota/owner": {"pending": 2},
            "submissions/pending": {"id": "pending", "pubId": PUBID, "authorId": "owner", "version": 4, "status": "pending", "createdAt": "2026-12-21T12:00:00Z"},
            "submissions/rejected": {"id": "rejected", "pubId": PUBID, "authorId": "owner", "version": 2, "status": "rejected", "reason": "Please reduce clipping."},
        }
        self.commits = []
        self.calls = []
    def get(self, path):
        return copy.deepcopy(self.documents.get(path))
    def query(self, collection, **equals):
        return [copy.deepcopy(value) for path, value in self.documents.items() if path.startswith(collection + "/")
                and all(value.get(key) == expected for key, expected in equals.items())]
    def commit(self, *writes):
        self.commits.append(writes)
        for path, fields, mask in writes:
            if mask:
                self.documents[path].update(fields)
            else:
                self.documents[path] = copy.deepcopy(fields)
    def call(self, url, body):
        self.calls.append((url, json.loads(body)))
        for write in json.loads(body)["writes"]:
            if "delete" in write:
                self.documents.pop(write["delete"].removeprefix(self.docs + "/"), None)
            else:
                update = write["update"]
                self.documents[update["name"].removeprefix(self.docs + "/")] = manage.marketplace.decode(update)


@pytest.fixture
def managed(tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "WORKSPACE", tmp_path)
    folder = tmp_path / "effects" / "managed-effect"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text('{}')
    (folder / "publication.json").write_text(json.dumps({"id": PUBID}))
    (folder / "effect.c").write_text('original source')
    fb = Firebase()
    session = SimpleNamespace(fb=fb, owner="owner", name="Owner")
    monkeypatch.setattr(manage.login, "session", lambda: session)
    return "managed-effect", folder, fb, session


def test_status_tracks_live_versions_review_and_rejection(managed):
    pid, folder, fb, session = managed
    state = manage.status(pid)
    assert state["live"]["version"] == 3
    assert state["live"]["promo_price"] == 10
    assert state["submissions"][0]["status"] == "pending"
    assert state["submissions"][1]["reason"] == "Please reduce clipping."
    fb.documents["effects/" + PUBID]["version"] = 4
    assert [version["version"] for version in manage.status(pid)["versions"]] == [4, 3]
    fb.documents.pop("effects/" + PUBID)
    state = manage.status(pid)
    assert state["live"] is None
    assert [version["version"] for version in state["versions"]] == [4, 3]
    assert manage.latest_version(pid, "community") == 4


def test_withdraw_only_own_pending_submission_and_adjust_quota(managed):
    pid, folder, fb, session = managed
    with pytest.raises(manage.SdkError):
        manage.withdraw(pid, "pending")
    with pytest.raises(manage.SdkError):
        manage.withdraw(pid, "rejected", confirmed=True)
    fb.documents["submissions/foreign"] = {"id": "foreign", "pubId": PUBID, "authorId": "another-user", "version": 5, "status": "pending"}
    with pytest.raises(manage.SdkError):
        manage.withdraw(pid, "foreign", confirmed=True)
    assert not fb.commits
    assert manage.withdraw(pid, "pending", confirmed=True)["ok"]
    assert fb.documents["submissions/pending"]["status"] == "withdrawn"
    assert fb.documents["quota/owner"]["pending"] == 1
    assert len(fb.commits) == 1


def test_unlist_is_atomic_and_keeps_ownership_files_and_versions(managed):
    pid, folder, fb, session = managed
    original_owner = copy.deepcopy(fb.documents["owners/" + PUBID])
    assert manage.unlist(pid, confirmed=True)["ok"]
    assert "effects/" + PUBID not in fb.documents
    assert fb.documents["community/owner"] == {"effects": ["another-effect"], "last": PUBID}
    assert fb.documents["owners/" + PUBID] == original_owner
    assert "fxids/dst-00007001" in fb.documents
    assert (folder / "effect.c").read_text() == "original source"
    assert len(fb.calls) == 1
    writes = fb.calls[0][1]["writes"]
    assert len(writes) == 2 and "delete" in writes[0]
    assert len(manage.status(pid)["versions"]) == 1
    assert manage.latest_version(pid, "community") == 3


def test_unlist_refuses_another_author_and_requires_confirmation(managed):
    pid, folder, fb, session = managed
    with pytest.raises(manage.SdkError):
        manage.unlist(pid)
    fb.documents["effects/" + PUBID]["authorId"] = "another-user"
    with pytest.raises(manage.SdkError):
        manage.unlist(pid, confirmed=True)
    assert not fb.calls


def test_verified_unlist_keeps_legacy_owner_record(managed):
    pid, folder, fb, session = managed
    fb.documents["effects/" + PUBID].pop("channel")
    fb.documents.pop("owners/" + PUBID)
    manage.unlist(pid, confirmed=True)
    assert fb.documents["owners/" + PUBID]["authorId"] == "owner"
    assert "channel" not in fb.documents["owners/" + PUBID]
    assert fb.documents["community/owner"]["effects"] == [PUBID, "another-effect"]


def test_new_effect_has_no_remote_lookup(managed, monkeypatch):
    pid, folder, fb, session = managed
    (folder / "publication.json").unlink()
    monkeypatch.setattr(manage.login, "session", lambda: pytest.fail("an unpublished project needs no remote query"))
    assert manage.status(pid) == {"ok": True, "id": None, "live": None, "submissions": [], "versions": []}


def test_api_protects_actions_and_forwards_to_management_worker(managed, monkeypatch):
    pid, folder, fb, session = managed
    called = []
    async def run(args, **kwargs):
        called.append((args, kwargs))
        return {"ok": True}
    monkeypatch.setattr("tonefx_studio.app.sdk.run", run)
    client = TestClient(app, base_url="http://127.0.0.1:8161")
    base = f"/api/projects/{pid}/publication"
    assert client.post(base + "/unlist", json={"yes": True}).status_code == 403
    assert client.post(base + "/unlist", json={}, headers=MARK).status_code == 409
    assert client.post(base + "/withdraw", json={"submission": "pending"}, headers=MARK).status_code == 409
    assert not called
    assert client.post(base + "/unlist", json={"yes": True}, headers=MARK).status_code == 200
    assert called[0][0] == ["unlist", pid, "--yes"]
    assert called[0][1]["module"] == "tonefx_studio.publication_manage"


def test_community_republication_advances_past_locally_known_version(managed, monkeypatch):
    pid, folder, fb, session = managed
    manage.status(pid)
    fb.documents.pop("effects/" + PUBID)
    monkeypatch.setattr(publication_cli.marketplace, "submissions", lambda *args: [])
    meta = {"pubId": PUBID, "slot": "DST", "fxid": "0x00007001"}
    result = publication_cli.publish_community(session, meta, {}, ["gp150"], dry=True, previous_version=manage.latest_version(pid, "community"))
    assert "version 4" in result
