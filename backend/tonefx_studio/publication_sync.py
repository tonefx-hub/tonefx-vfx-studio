"""Bring the signed-in author's listed effects into the library, through the SDK transport. It only reads the marketplace.

    not here yet            downloaded with its source, keeping its id and its publication: it can be edited and published again
    here, newer listed      replaced only when the local code is still what was published before; edited code is never touched
    deleted here            comes back only when the person asks (the button), not on the sync the library does when it opens
"""
import argparse
import contextlib
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse

from tonefx_vfx import SdkError, login, marketplace, port

from . import cparams, pedals, projects, publication
from .publication_manage import PUBLICATION_ID

FILE_MAX = 1 << 20


def _signed_in():
    return bool(os.environ.get("VFX_SDK_REFRESH_TOKEN") or login.load(marketplace.Settings()))


def _fetch(fb, path):
    url = "%s/%s?alt=media" % (fb.s.storage, urllib.parse.quote(path, safe=""))
    data = fb.call(url, scheme="Firebase", raw=True)
    if len(data) > FILE_MAX:
        raise SdkError("%s é grande demais" % path.rsplit("/", 1)[-1])
    return data


def _folder(entry):
    root = "community/" + entry["authorId"] if entry.get("channel") == "community" else "published"
    return "%s/%s/v%d" % (root, entry["id"], int(entry["version"]))


def _source(session, entry):
    """the listed version's source: beside the listing, or (private and Verified) in the submission that was approved"""
    name = (entry.get("files") or {}).get("source")
    places = [_folder(entry) + "/" + name] if name in ("effect.c", "private.c") else []
    if entry.get("channel") != "community":
        places += ["submissions/%s/%s/effect.c" % (session.owner, s["id"])
                   for s in marketplace.submissions(session.fb, session.owner, entry["id"])
                   if s.get("status") == "approved" and s.get("version") == entry["version"] and not s.get("port")]
    for path in places:
        try:
            return _fetch(session.fb, path).decode("utf-8")
        except urllib.error.HTTPError as error:
            if error.code not in (403, 404):
                raise
        except UnicodeDecodeError:
            raise SdkError("o código publicado não é texto UTF-8")
    raise SdkError("o código desta versão não está disponível no marketplace")


def _files(text):
    files = port.split_sources(text)                    # refuses anything but plain .c/.h names
    if not any(cparams.is_portable(source) for source in files.values()):
        raise SdkError("usa a interface antiga do fx-studio, que o SDK não compila")
    return files


def _targets(entry):
    known = {t: {} for t in port.targets_of(entry) if t in pedals.targets()}
    if not known:
        raise SdkError("o SDK instalado não compila para os pedais deste efeito")
    return known


def _write_sources(folder, files):
    for path in list(folder.iterdir()):
        if path.suffix in (".c", ".h") and path.name not in files:
            path.unlink()
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8", newline="")


def _write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _add(session, entry, text):
    """a new folder, moved into the library only when it is complete"""
    files, name = _files(text), str(entry.get("name") or entry["id"])
    manifest = {"manifest": 2, "sources": [n for n in files if n.endswith(".c")], "id": entry["fxid"],
                "targets": _targets(entry), "title": name[:80]}
    if '"%s"' % name not in text:                       # the name was not the one in the code: keep the published one
        manifest["name"] = name
    projects.effects_dir().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".sync-", dir=projects.effects_dir()) as tmp:
        folder = type(projects.effects_dir())(tmp) / "effect"
        folder.mkdir()
        _write_sources(folder, files)
        _write_json(folder / "manifest.json", manifest)
        _write_json(folder / "publication.json", {"id": entry["id"]})
        _write_json(folder / "publish.json", {
            "channel": entry.get("channel") or "verified", "description": entry.get("description") or "",
            "price": entry.get("price") or 0, "promoPrice": entry.get("promoPrice"), "video": entry.get("video") or "",
            "license": entry.get("license") if entry.get("openSource") else None})
        if (entry.get("files") or {}).get("cover") == "cover.webp":
            with contextlib.suppress(SdkError, OSError):    # the picture is not worth losing the effect for
                picture = _fetch(session.fb, _folder(entry) + "/cover.webp")
                if len(picture) <= publication.COVER_MAX:
                    (folder / "cover.webp").write_bytes(picture)
        pid = projects._unique(projects._slug(name))
        shutil.move(str(folder), str(projects.effects_dir() / pid))
    return pid


def _update(pid, entry, text):
    files, targets, folder = _files(text), _targets(entry), projects.folder(pid)
    _write_sources(folder, files)
    manifest = projects._read_manifest(folder)
    manifest["sources"] = [n for n in files if n.endswith(".c")]
    manifest["targets"] = {**targets, **{t: v for t, v in manifest.get("targets", {}).items() if t in targets}}
    _write_json(folder / "manifest.json", manifest)
    projects._report_path(pid).unlink(missing_ok=True)      # it was about the code before


def sync(*, restore=False, session=None):
    session = session or login.session()
    listed = [e for e in session.fb.query("effects", authorId=session.owner) if e.get("authorId") == session.owner
              and isinstance(e.get("id"), str) and PUBLICATION_ID.fullmatch(e["id"])]
    here = {}
    for row in projects.list_effects():
        pubid = projects.publication_of(row["id"])
        if pubid:
            here.setdefault(pubid, row["id"])
    before, removed = projects.load_market(), projects.load_removed()
    state, out = {}, {"added": [], "updated": [], "kept": [], "failed": [], "removed": 0}
    for entry in sorted(listed, key=lambda e: e["id"]):
        pubid, pid, name = entry["id"], here.get(entry["id"]), str(entry.get("name") or entry["id"])
        if pid is None and pubid in removed and not restore:
            out["removed"] += 1
            continue
        known = before.get(pid) if pid else None
        if known and known.get("pubId") != pubid:
            known = None
        record = {"pubId": pubid, "version": entry["version"], "channel": entry.get("channel") or "verified"}
        if known and known.get("version") == entry["version"] and known.get("sha"):
            state[pid] = {**record, "sha": known["sha"]}
            continue
        try:
            text = _source(session, entry)
            sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if pid is None:
                pid = _add(session, entry, text)
                removed.discard(pubid)
                out["added"].append(name)
            else:
                mine = projects.source_sha(pid)
                if mine != sha:
                    if known and known.get("sha") and mine == known["sha"]:
                        _update(pid, entry, text)
                        out["updated"].append(name)
                    else:
                        out["kept"].append(name)
            state[pid] = {**record, "sha": sha}
        except (SdkError, OSError, ValueError, KeyError) as error:
            out["failed"].append({"name": name, "reason": str(error)})
            if pid:                                         # still listed; without `sha` the next sync tries again
                state[pid] = {**record, "sha": None, **({"version": known["version"], "sha": known["sha"]} if known else {})}
    projects.save_market(state)
    if restore:
        projects.save_removed(removed)
    return {"ok": True, "signed_in": True, **out}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--restore", action="store_true", help="also bring back the effects deleted here")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = sync(restore=args.restore) if _signed_in() else {"ok": True, "signed_in": False}
    except (SdkError, OSError, ValueError) as error:
        result = {"ok": False, "error": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
