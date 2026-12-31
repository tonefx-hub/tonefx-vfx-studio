import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tonefx_studio import projects, publication, publication_cli, sdk
from tonefx_studio.app import app
from tonefx_studio.config import WORKSPACE

MARK = {"x-tonefx-studio": "1"}
# A 1x1 WebP fixture; the Studio stores the browser's already resized image.
COVER = "data:image/webp;base64,UklGRh4AAABXRUJQVlA4TBEAAAAvAAAAAAfQ//73v/+BiOh/AAA="


@pytest.fixture
def effect():
    client = TestClient(app, base_url="http://127.0.0.1:8161")
    response = client.post("/api/projects", json={"title": "Publication Drive", "template": "drive", "pedal": "gp150", "block": "DRIVE"}, headers=MARK)
    assert response.status_code == 201, response.text
    pid = response.json()["id"]
    yield client, pid
    client.delete(f"/api/projects/{pid}", headers=MARK)


def details(**changes):
    return {"channel": "verified", "description": "Um overdrive suave para guitarra.", "price": 12.5, "promo_price": 8, "license": "MIT", "video": "https://youtu.be/dQw4w9WgXcQ",
            "cover": COVER, "knob_defaults": True, "tested_on_device": True, **changes}


def test_publication_fields_round_trip_and_validation(effect):
    client, pid = effect
    url = f"/api/projects/{pid}/publication"
    assert client.get(url).json()["cover"] is None
    saved = client.put(url, json=details(), headers=MARK)
    assert saved.status_code == 200, saved.text
    read = client.get(url).json()
    assert read["video"] == "dQw4w9WgXcQ"
    assert read["cover"] == COVER
    assert read["price"] == 12.5 and read["license"] == "MIT"
    assert read["promo_price"] == 8
    assert read["channel"] == "verified"
    assert read["knob_defaults"] and read["tested_on_device"]
    for bad in ({"video": "https://evil.example/watch?v=dQw4w9WgXcQ"}, {"cover": "data:image/webp;base64,YmFk"}, {"price": -1}, {"license": "not-a-license"},
                {"promo_price": 0}, {"promo_price": 12.5}, {"promo_price": 15}, {"price": 0}, {"channel": "unknown"}):
        assert client.put(url, json=details(**bad), headers=MARK).status_code == 422
        assert client.get(url).json() == read
    assert client.put(url, json=details(cover=None, license=None, promo_price=None), headers=MARK).status_code == 200
    assert client.get(url).json()["promo_price"] is None
    assert client.get(url).json()["cover"] is None
    assert not (projects.folder(pid) / "cover.webp").exists()


def test_current_knobs_and_video_reach_sdk_package_without_live_submission(effect, monkeypatch):
    client, pid = effect
    original_run = sdk.run
    called = []

    async def run(args, **kwargs):
        if kwargs.get("module") == "tonefx_studio.publication_cli":
            called.append(args)
            return {"ok": True, "result": "would send version 1"}
        return await original_run(args, **kwargs)

    monkeypatch.setattr(sdk, "run", run)
    response = client.post(f"/api/projects/{pid}/publish", json={**details(), "knobs": {"Drive": 55}, "recording": "clip-cream", "dry_run": True}, headers=MARK)
    assert response.status_code == 200, response.text
    assert response.json()["project"]["manifest"]["params"][0]["default"] == 55
    assert called and "--dry-run" in called[0]
    assert called[0][called[0].index("--channel") + 1] == "verified"
    assert publication.load(pid)["video"] == "dQw4w9WgXcQ"

    class Firebase:
        def get(self, path):
            return None
        def upload(self, *args):
            pytest.fail("a dry run must not upload")
        def commit(self, *args):
            pytest.fail("a dry run must not write remotely")

    monkeypatch.chdir(WORKSPACE)
    monkeypatch.setattr(publication_cli.login, "session", lambda: SimpleNamespace(publish=True, verified=True, fb=Firebase(), owner="test", name="Test"))
    monkeypatch.setattr(publication_cli.marketplace, "submissions", lambda *args: [])
    args = publication_cli.cli.parser().parse_args(["publish", pid, "--channel", "verified", "--dry-run", "--json"])
    result = publication_cli.publish(args)
    assert result["submission"]["video"] == "dQw4w9WgXcQ"
    assert result["submission"]["promoPrice"] == 8
    assert result["submission"]["files"]["cover"] == "cover.webp"
    assert result["submission"]["params"][0]["default"] == 55

    # Turning the option off preserves the source defaults, even if the test knobs change.
    response = client.post(f"/api/projects/{pid}/publish", json={**details(knob_defaults=False), "knobs": {"Drive": 80}, "dry_run": True}, headers=MARK)
    assert response.status_code == 200, response.text
    assert projects.get(pid)["manifest"]["params"][0]["default"] == 55


@pytest.mark.parametrize("change", [{"video": "newVideo001"}, {"price": 2}, {"license": "MIT"}, {"promoPrice": 5}])
def test_metadata_only_changes_create_new_submission(monkeypatch, change):
    meta = {"pubId": "test", "slot": "DST", "fxid": "0x70001", "sha256": "same-build", "description": "same description", "price": 20,
            "license": None, "video": "oldVideo001", "files": {"vfx": "effect.vfx"}, "params": [], "flags": []}
    old = {**meta, "version": 1, "status": "approved"}
    monkeypatch.setattr(publication_cli.marketplace, "submissions", lambda *args: [old])
    monkeypatch.setattr(publication_cli.marketplace, "pending_of", lambda *args: 0)

    class Firebase:
        writes = None
        uploads = []
        def get(self, path):
            return None
        def upload(self, *args):
            self.uploads.append(args)
        def commit(self, *writes):
            self.writes = writes

    fb = Firebase()
    session = SimpleNamespace(fb=fb, owner="owner", name="Author")
    assert "version 2" in publication_cli.submit(session, {**meta, **change}, {"effect.vfx": b"effect"})
    assert fb.writes[0][1][next(iter(change))] == next(iter(change.values()))
    assert fb.writes[0][1]["authorId"] == "owner"


def test_publish_requires_confirmation_before_local_mutation(effect):
    client, pid = effect
    before = projects.get(pid)["source"]
    response = client.post(f"/api/projects/{pid}/publish", json={**details(), "knobs": {"Drive": 55}}, headers=MARK)
    assert response.status_code == 409
    assert projects.get(pid)["source"] == before


@pytest.mark.parametrize("channel,listed,can_publish,can_verified,confirmed,expected", [
    ("community", None, True, False, True, "community"),
    ("verified", None, False, True, False, "verified"),
    ("verified", "community", True, False, True, "verification"),
    ("verified", "verified", True, False, True, "verified"),
    ("community", None, False, True, True, "denied"),
    ("community", None, True, False, False, "denied"),
    ("verified", None, True, False, True, "denied"),
    ("verified", "community", False, True, True, "denied"),
    ("verified", "community", True, False, False, "denied"),
])
def test_channel_routing_and_permissions(monkeypatch, tmp_path, channel, listed, can_publish, can_verified, confirmed, expected):
    work = SimpleNamespace(build=str(tmp_path), effect_dir=lambda effect: str(tmp_path / effect))
    session = SimpleNamespace(publish=can_publish, verified=can_verified, owner="owner", name="Author", fb=SimpleNamespace(confirmed=confirmed))
    monkeypatch.setattr(publication_cli.cli.ws.Workspace, "find", lambda: work)
    monkeypatch.setattr(publication_cli.cli.builds, "prebuild", lambda work: None)
    monkeypatch.setattr(publication_cli.port, "origin", lambda folder: None)
    monkeypatch.setattr(publication_cli.login, "session", lambda: session)
    monkeypatch.setattr(publication_cli.marketplace, "listing_of", lambda *args: {"channel": listed} if listed else None)
    meta = {"pubId": "id", "target": "gp150", "price": 20, "files": {"vfx": "gp150.vfx"}}
    monkeypatch.setattr(publication_cli.package, "pack", lambda *args, **kwargs: (meta, {"gp150.vfx": b"original"}))
    monkeypatch.setattr(publication_cli.package, "_json", lambda *args: {"video": "dQw4w9WgXcQ", "promoPrice": 5})
    monkeypatch.setattr(publication_cli.package, "_write_json", lambda *args: None)
    artifact = tmp_path / "compiled.vfx"
    artifact.write_bytes(b"all pedal builds")
    monkeypatch.setattr(publication_cli.cli.builds, "build", lambda *args: {
        "file": str(artifact), "targets": [{"target": "gp150", "ok": True}, {"target": "gp50", "ok": True}]})
    sent = []
    def community(session, meta, data, targets, dry, previous_version=0):
        assert targets == ["gp150", "gp50"]
        assert data["gp150.vfx"] == b"all pedal builds"
        sent.append("community")
        return "simulated Community"
    def verified(session, meta, data, dry):
        sent.append("verified")
        return "simulated Verified"
    def verification(fb, owner, name, meta, data, dry):
        sent.append("verification")
        return "simulated verification"
    monkeypatch.setattr(publication_cli, "publish_community", community)
    monkeypatch.setattr(publication_cli, "submit", verified)
    monkeypatch.setattr(publication_cli.marketplace, "request_verification", verification)
    monkeypatch.setattr("tonefx_studio.publication_manage.latest_version", lambda *args: 0)
    args = publication_cli.cli.parser().parse_args(["publish", "effect", "--channel", channel, "--dry-run", "--json"])
    if expected == "denied":
        with pytest.raises(publication_cli.SdkError):
            publication_cli.publish(args)
        assert sent == []
    else:
        result = publication_cli.publish(args)
        assert sent == [expected]
        assert result["channel"] == channel
        if expected == "community":
            assert result["targets"] == ["gp150", "gp50"]
            assert "gp200" in [t["target"] for t in result["leftOut"]] and "gp50" not in [t["target"] for t in result["leftOut"]]
        else:
            assert "leftOut" not in result
        assert result["submission"]["video"] == "dQw4w9WgXcQ"
        assert result["submission"]["promoPrice"] == 5


@pytest.mark.parametrize("initial_promo", [None, 5])
def test_community_preserves_video_promotion_and_metadata_only_updates(monkeypatch, initial_promo):
    monkeypatch.setattr(publication_cli.marketplace, "submissions", lambda *args: [])
    class Firebase:
        def __init__(self):
            self.documents = {}
            self.uploads = []
            self.operations = []
        def get(self, path):
            return self.documents.get(path)
        def upload(self, *args):
            self.uploads.append(args)
        def commit(self, *writes):
            self.operations.append(writes)
            for path, data, mask in writes:
                if mask:
                    previous = self.documents[path]
                    for field in mask:
                        if field in data:
                            previous[field] = data[field]
                        else:
                            previous.pop(field, None)
                else:
                    self.documents[path] = dict(data)
    fb = Firebase()
    session = SimpleNamespace(fb=fb, owner="owner", name="Author")
    meta = {"pubId": "effect", "name": "Effect", "target": "gp150", "slot": "DST", "fxid": "0x00070001", "sha256": "same-build",
            "price": 20, "promoPrice": initial_promo, "description": "A soft drive", "license": None, "openSource": False,
            "video": "dQw4w9WgXcQ", "preview": {}, "params": [], "files": {"vfx": "gp150.vfx", "source": "effect.c"}}
    data = {"gp150.vfx": b"effect", "effect.c": b"source"}
    assert "version 1" in publication_cli.publish_community(session, meta, data, ["gp150"])
    assert fb.documents["effects/effect"].get("promoPrice") == initial_promo
    assert fb.documents["effects/effect"]["video"] == "dQw4w9WgXcQ"
    assert fb.documents["effects/effect"]["files"]["source"] == "private.c"
    assert len(fb.operations) == 1
    assert fb.operations[0][0][1].get("promoPrice") == initial_promo
    assert fb.operations[0][0][2] is None
    updated = {**meta, "promoPrice": 4}
    assert "updated the promotional price" in publication_cli.publish_community(session, updated, data, ["gp150"])
    assert fb.documents["effects/effect"]["version"] == 1
    assert fb.documents["effects/effect"]["promoPrice"] == 4
    uploads = len(fb.uploads)
    assert "unchanged" in publication_cli.publish_community(session, updated, data, ["gp150"])
    assert len(fb.uploads) == uploads
    assert "updated the promotional price" in publication_cli.publish_community(session, {**updated, "promoPrice": None}, data, ["gp150"])
    assert "promoPrice" not in fb.documents["effects/effect"]
    assert len(fb.uploads) == uploads
