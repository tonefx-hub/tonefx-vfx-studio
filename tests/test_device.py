"""Testar no Pedal: the SDK's answers are imitated, no pedal is touched"""
import pytest
from fastapi.testclient import TestClient

from tonefx_studio import device, sdk
from tonefx_studio.app import app

MARK = {"x-tonefx-studio": "1"}
LIST = """gp150, ABI 1
  1    7980 bytes  drive 0x038DD66B @Drive Glory
  2    7980 bytes  delay 0x7F000010 Big One [part 1 of 2]
  3    7980 bytes  (empty)"""


@pytest.fixture
def pedal(monkeypatch):
    """answers: what the SDK says, one per call; calls: what it was asked"""
    class Pedal:
        answers, calls = [], []
    Pedal.answers, Pedal.calls = [], []

    async def run(args, **kw):
        Pedal.calls.append(args)
        ok, text = Pedal.answers.pop(0)
        return {"ok": ok, "output": text}
    monkeypatch.setattr(sdk, "run", run)
    monkeypatch.setattr("tonefx_studio.app._folder", lambda pid: None)
    return Pedal


@pytest.fixture
def client():
    return TestClient(app, base_url="http://127.0.0.1:8160")


def write(client, **body):
    return client.post("/api/projects/fx/install", json={"target": "gp150", "slot": 3, "yes": True, **body}, headers=MARK)


def test_reads_the_slots(client, pedal):
    pedal.answers = [(True, LIST)]
    one, two, three = client.get("/api/pedals/gp150/slots").json()
    assert (one["slot"], one["id"], one["name"], one["empty"]) == (1, "0x038DD66B", "@Drive Glory", False)
    assert (two["name"], two["part"]) == ("Big One", 1)
    assert three["empty"] and three["name"] is None


def test_gp50_offers_only_the_slot_the_sdk_writes_to(client, pedal):
    pedal.answers = [(True, "gp50, ABI 1\n1: empty\n2: other data")]
    assert [(s["slot"], s["empty"]) for s in client.get("/api/pedals/gp50/slots").json()] == [(1, True)]


def test_looks_for_the_other_model_of_the_same_target(client, pedal):
    pedal.answers = [(False, "error: no MIDI port matching 'GP-150'. Outputs: []"), (True, LIST)]
    assert client.get("/api/pedals/gp150/slots").status_code == 200
    assert [c[c.index("--port") + 1] for c in pedal.calls] == ["GP-150", "GP-180"]


def test_says_when_there_is_no_pedal_or_it_cannot_be_written(client, pedal):
    pedal.answers = [(False, "error: no MIDI port matching 'x'")] * 2
    r = client.get("/api/pedals/gp150/slots")
    assert r.status_code == 422 and "cabo USB" in r.json()["detail"]["message"]
    assert client.get("/api/pedals/matribox2pro/slots").status_code == 422


def test_writes_and_restarts_only_with_a_yes(client, pedal):
    assert write(client, yes=False).status_code == 409 and not pedal.calls
    pedal.answers = [(True, "stored"), (True, "the pedal is restarting")]
    assert write(client, restart=True).json() == {"ok": True, "restarted": True, "warning": None}
    assert "--overwrite" not in pedal.calls[0] and "--restart" not in pedal.calls[0]
    assert pedal.calls[1][:3] == ["install", "--restart", "--yes"]


def test_never_replaces_a_slot_the_person_did_not_agree_to(client, pedal):
    held = 'error: slot 3 holds "A", slot 4 holds "B": nothing written (--yes overwrites)'
    pedal.answers = [(False, held)]
    r = write(client, replace=[3], restart=True)
    assert r.status_code == 409 and [e["message"] for e in r.json()["detail"]["errors"]] == ["3", "4"]
    assert len(pedal.calls) == 1
    pedal.answers = [(False, held), (True, "stored")]
    assert write(client, replace=[3, 4]).status_code == 200
    assert "--overwrite" in pedal.calls[-1]


def test_a_failed_write_does_not_restart_and_a_failed_restart_is_a_warning(client, pedal):
    pedal.answers = [(False, "error: the pedal refused the effect: write failed (status 7)")]
    r = write(client, restart=True)
    assert r.status_code == 422 and "write failed" in r.json()["detail"]["message"] and len(pedal.calls) == 1
    pedal.answers = [(True, "stored"), (False, "error: no reply to command 0x1002")]
    r = write(client, restart=True).json()
    assert r["ok"] and not r["restarted"] and "não reiniciou" in r["warning"]


def test_the_lists_of_the_sdk_are_the_ones_used_here():
    from tonefx_vfx import cli
    from tonefx_studio import pedals
    assert set(pedals.NO_RESTART) == set(cli.NO_RESTART)
    assert device.parse_slots("nothing here") == []
