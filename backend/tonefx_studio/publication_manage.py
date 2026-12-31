"""Track publications and manage only the signed-in author's listings through the SDK transport."""
import argparse
import contextlib
import json
import re
import sys
import urllib.error

from tonefx_vfx import SdkError, login, marketplace

from . import projects

PUBLICATION_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def publication_id(pid):
    path = projects.folder(pid) / "publication.json"
    if not path.is_file():
        return None
    pubid = json.loads(path.read_text(encoding="utf-8")).get("id")
    if not isinstance(pubid, str) or not PUBLICATION_ID.fullmatch(pubid):
        raise SdkError("O identificador da publicação é inválido.")
    return pubid


def _own_listing(session, pubid):
    listed = marketplace.listing_of(session.fb, pubid)
    if listed and listed.get("authorId") != session.owner:
        raise SdkError("Esta publicação pertence a outra conta.")
    return listed


def _version(entry, channel):
    targets = entry.get("targets") or ([entry["target"]] if entry.get("target") else [])
    return {"version": entry["version"], "channel": channel, "price": entry.get("price", 0),
            "promo_price": entry.get("promoPrice"), "license": entry.get("license"),
            "publishedAt": entry.get("updatedAt") or entry.get("reviewedAt") or entry.get("releasedAt") or entry.get("createdAt"),
            "targets": targets}


def latest_version(pid, channel):
    path = projects.folder(pid) / ".studio-publications.json"
    try:
        history = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return 0
    if not isinstance(history, list):
        return 0
    return max((entry["version"] for entry in history if isinstance(entry, dict) and entry.get("channel") == channel
                and isinstance(entry.get("version"), int)), default=0)


def _versions(pid, listed, submissions):
    path = projects.folder(pid) / ".studio-publications.json"
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(previous, list):
            previous = []
    except (FileNotFoundError, ValueError):
        previous = []
    known = {(row["channel"], row["version"]): row for row in previous if isinstance(row, dict) and "channel" in row and "version" in row}
    for row in submissions:
        if row.get("status") == "approved" and not row.get("port"):
            version = _version(row, "verified")
            known[("verified", version["version"])] = version
    if listed:
        version = _version(listed, listed.get("channel") or "verified")
        known[(version["channel"], version["version"])] = version
    result = sorted(known.values(), key=lambda row: (row["version"], row.get("publishedAt") or ""), reverse=True)
    if result != previous:
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def status(pid, session=None):
    pubid = publication_id(pid)
    if not pubid:
        return {"ok": True, "id": None, "live": None, "submissions": [], "versions": []}
    session = session or login.session()
    listed = _own_listing(session, pubid)
    mine = marketplace.submissions(session.fb, session.owner, pubid)
    fields = ("id", "version", "status", "reason", "createdAt", "reviewedAt", "price", "openSource", "license", "port")
    submissions = [{key: row.get(key) for key in fields} for row in mine]
    submissions.sort(key=lambda row: (row["version"], row.get("createdAt") or ""), reverse=True)
    live = {**_version(listed, listed.get("channel") or "verified"), "name": listed.get("name")} if listed else None
    return {"ok": True, "id": pubid, "live": live, "submissions": submissions, "versions": _versions(pid, listed, mine)}


def withdraw(pid, sid, *, confirmed=False):
    if not confirmed:
        raise SdkError("Confirme a retirada do envio.")
    pubid = publication_id(pid)
    if not pubid:
        raise SdkError("Este efeito ainda não tem publicação.")
    session = login.session()
    mine = marketplace.submissions(session.fb, session.owner, pubid)
    submission = next((row for row in mine if row.get("id") == sid and row.get("authorId") == session.owner and row.get("pubId") == pubid), None)
    if not submission or submission.get("status") != "pending":
        raise SdkError("Só é possível retirar um envio seu que ainda está em revisão.")
    marketplace.withdraw(session.fb, session.owner, sid)
    return {"ok": True}


def unlist(pid, *, confirmed=False):
    if not confirmed:
        raise SdkError("Confirme a retirada do efeito do ar.")
    pubid = publication_id(pid)
    if not pubid:
        raise SdkError("Este efeito ainda não tem publicação.")
    session = login.session()
    listed = _own_listing(session, pubid)
    if not listed:
        return {"ok": True, "result": "O efeito já está fora do ar."}
    _versions(pid, listed, [])
    fb = session.fb
    changes = []
    if not fb.get("owners/" + pubid):
        changes.append(("owners/" + pubid, {"authorId": session.owner, "createdAt": marketplace.now()}))
    if listed.get("channel") == "community":
        shelf = (fb.get("community/" + session.owner) or {}).get("effects", [])
        if pubid in shelf:
            changes.append(("community/" + session.owner, {"effects": [item for item in shelf if item != pubid], "last": pubid}))
    writes = [{"delete": fb.docs + "/effects/" + pubid}]
    writes += [{"update": {"name": fb.docs + "/" + path, "fields": {key: marketplace.encode(value) for key, value in fields.items()}}} for path, fields in changes]
    fb.call(fb.s.firestore + fb.docs + ":commit", json.dumps({"writes": writes}).encode())
    return {"ok": True, "result": "Efeito retirado do ar."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "withdraw", "unlist"))
    parser.add_argument("effect")
    parser.add_argument("--submission")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            if args.action == "status":
                result = status(args.effect)
            elif args.action == "withdraw":
                result = withdraw(args.effect, args.submission, confirmed=args.yes)
            else:
                result = unlist(args.effect, confirmed=args.yes)
    except (SdkError, OSError, ValueError, projects.NotFound) as error:
        result = {"ok": False, "error": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
