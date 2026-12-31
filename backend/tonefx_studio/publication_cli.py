"""SDK publication with the legacy Studio's optional video metadata.

The SDK packages covers already, but drops video metadata and does not
recognize metadata-only updates. Keep its package validation, login and Firebase
transport, while sending the complete publication details.
"""
import contextlib
import json
import os
import sys
import urllib.error

from tonefx_vfx import SdkError, cli, login, marketplace, package, port


def submit(session, meta, data, dry=False):
    fb, owner, pubid = session.fb, session.owner, meta["pubId"]
    mine = [entry for entry in marketplace.submissions(fb, owner, pubid) if not entry.get("port")]
    last = next((entry for entry in reversed(mine) if entry["status"] != "withdrawn"), None)
    def same(entry):
        return [entry.get(key) for key in ("sha256", "description", "price", "promoPrice", "license", "video", "coverSha256", "flags", "params")] + [(entry.get("di") or {}).get("alias")]
    if last and same(last) == same(meta):
        return "nothing to send: unchanged since v%d (%s)" % (last["version"], last["status"])
    held = fb.get("fxids/%s-%08x" % (meta["slot"].lower(), int(meta["fxid"], 16)))
    if held and held["pubId"] != pubid:
        raise SdkError("O número deste efeito pertence a outro autor. Altere o ID, compile e teste novamente.")
    version = 1 + max((entry["version"] for entry in mine), default=0)
    if dry:
        return "would send version %d" % version
    for entry in mine:
        if entry["status"] == "pending":
            marketplace.withdraw(fb, owner, entry["id"])
    sid = "%s.v%d" % (pubid, version)
    for key, kind in marketplace.KINDS:
        name = meta["files"].get(key)
        if name:
            fb.upload("submissions/%s/%s/%s" % (owner, sid, name), data[name], kind)
    document = dict(meta, id=sid, version=version, status="pending", reason=None, authorId=owner,
                    authorName=session.name, createdAt=marketplace.now())
    fb.commit(("submissions/" + sid, document, None),
              ("quota/" + owner, {"pending": marketplace.pending_of(fb, owner) + 1, "last": sid}, None))
    return "sent version %d for review" % version


def update_community_promo(session, meta):
    """Change only the promotion of an existing listing without retransmitting the effect files."""
    promo = meta.get("promoPrice")
    fields = {"promoPrice": promo} if promo is not None else {}
    try:
        session.fb.commit(("effects/" + meta["pubId"], fields, ["promoPrice"]))
    except urllib.error.HTTPError as error:
        raise SdkError("O efeito está publicado na Community, mas o marketplace recusou a atualização do preço com desconto (HTTP %d)." % error.code) from None


def publish_community(session, meta, data, targets, dry=False, previous_version=0):
    """SDK Community workflow, retaining video and promotional price in its listing and change check."""
    fb, owner, pubid = session.fb, session.owner, meta["pubId"]
    listed = marketplace.listing_of(fb, pubid)
    owned = fb.get("owners/" + pubid)
    if listed and (listed.get("channel") != "community" or listed.get("authorId") != owner):
        raise SdkError("Este efeito pertence a outra conta ou já é Verified. Confira o destino da publicação.")
    if owned and (owned.get("channel") != "community" or owned.get("authorId") != owner):
        raise SdkError("Este efeito pertence a outra conta ou foi publicado como Verified.")
    shelf = (fb.get("community/" + owner) or {}).get("effects", [])
    if pubid not in shelf and len(shelf) >= marketplace.COMMUNITY_MAX:
        raise SdkError("A Community aceita no máximo %d efeitos por conta." % marketplace.COMMUNITY_MAX)
    fields = ("sha256", "description", "price", "license", "coverSha256", "video", "promoPrice", "params")
    same_content = listed and all(listed.get(key) == meta.get(key) for key in fields if key != "promoPrice") and listed.get("targets") == targets
    if same_content:
        if listed.get("promoPrice") == meta.get("promoPrice"):
            return "nothing to send: unchanged since v%d" % listed["version"]
        if dry:
            return "would update the promotional price in the Community"
        update_community_promo(session, meta)
        return "updated the promotional price in the Community"
    if listed and (listed["fxid"], listed["slot"]) != (meta["fxid"], meta["slot"]):
        raise SdkError("Um efeito publicado mantém o ID e o bloco.")
    key = "%s-%s" % (meta["slot"].lower(), meta["fxid"][2:])
    held = fb.get("fxids/" + key)
    if held and held["pubId"] != pubid:
        raise SdkError("O ID deste efeito já pertence a outra publicação.")
    versions = [entry["version"] for entry in marketplace.submissions(fb, owner, pubid)]
    version = 1 + max(versions + ([listed["version"]] if listed else [0]) + [previous_version])
    if dry:
        return "would publish version %d in the Community" % version
    names = dict(meta["files"], source="effect.c" if meta["openSource"] else "private.c")
    for attempt in range(10):
        folder = "community/%s/%s/v%d" % (owner, pubid, version)
        try:
            for part, kind in marketplace.KINDS:
                if names.get(part):
                    fb.upload("%s/%s" % (folder, names[part]), data[meta["files"][part]], kind)
            break
        except marketplace.Taken:
            if attempt == 9:
                raise
            version += 1
    when = marketplace.now()
    document = {key: meta.get(key) for key in marketplace._LISTED if key not in ("video", "promoPrice")}
    if meta.get("video"):
        document["video"] = meta["video"]
    if meta.get("promoPrice") is not None:
        document["promoPrice"] = meta["promoPrice"]
    document.update(id=pubid, channel="community", author=session.name, authorId=owner, targets=targets,
                    fxidKey=key, previewInfo=meta["preview"], version=version, files=dict(names, cover=names.get("cover")),
                    releasedAt=(listed or {}).get("releasedAt") or when,
                    createdAt=(listed or {}).get("createdAt") or when, updatedAt=when)
    for field in ("coverSha256", "derivedFrom"):
        if meta.get(field):
            document[field] = meta[field]
    writes = [("effects/" + pubid, document, None)]
    if not owned:
        writes.append(("owners/" + pubid, {"authorId": owner, "createdAt": when, "channel": "community"}, None))
    if not held:
        writes.append(("fxids/" + key, {"fxid": meta["fxid"], "slot": meta["slot"], "pubId": pubid,
            "authorId": owner, "name": meta["name"], "target": meta["target"], "origin": "community", "createdAt": when}, None))
    if pubid not in shelf:
        writes.append(("community/" + owner, {"effects": shelf + [pubid], "last": pubid}, None))
    fb.commit(*writes)
    return "published version %d in the Community" % version


def publish(args):
    work = cli.ws.Workspace.find()
    folder = work.effect_dir(args.effect)
    # Downloaded publications keep the SDK's ownership and porting rules.
    if port.origin(folder):
        return cli.cmd_publish(args)[0]
    session = login.session()
    cli.builds.prebuild(work)
    meta, data = package.pack(folder, work.build, os.path.join(work.build, "publish", args.effect), args.tested_on_device,
                              description=args.description, price=args.price, license=args.license)
    saved = package._json(os.path.join(folder, "publish.json"), {})
    if saved.get("video"):
        from .publication import youtube_id
        meta["video"] = youtube_id(saved["video"])
    if saved.get("promoPrice") is not None:
        from .publication import validate_promo
        validate_promo(meta["price"], saved["promoPrice"])
        meta["promoPrice"] = saved["promoPrice"]
    package._write_json(os.path.join(work.build, "publish", args.effect, "meta.json"), meta)
    listed = marketplace.listing_of(session.fb, meta["pubId"])
    verifying = args.channel == "verified" and bool(listed) and listed.get("channel") == "community"
    if args.channel == "community" or verifying:
        if not session.publish:
            raise SdkError("Esta conta ainda não tem permissão para publicar na Community.")
        if not session.fb.confirmed:
            raise SdkError("Confirme o e-mail da conta do marketplace antes de publicar na Community ou pedir verificação.")
    elif not (session.verified or listed):
        raise SdkError("Uma publicação nova no Verified exige acesso Verified. Você também pode publicar na Community primeiro e solicitar verificação.")
    chosen = {}
    if args.channel == "community":
        built = cli.builds.build(folder, os.path.join(work.build, "publish", args.effect), None)
        targets = [target["target"] for target in built["targets"] if target["ok"]]
        chosen = {"targets": targets, "leftOut": cli.builds.left_out(built)}
        if meta["target"] not in targets:
            raise SdkError("O efeito não compilou para o destino do preview.")
        with open(built["file"], "rb") as source:
            data[meta["files"]["vfx"]] = source.read()
        os.remove(built["file"])
        from .publication_manage import latest_version
        previous_version = latest_version(args.effect, "community")
        send = lambda dry: publish_community(session, meta, data, targets, dry, previous_version=previous_version)
        question = "Publicar este efeito AGORA na Community, sem revisão?"
    elif verifying:
        send = lambda dry: marketplace.request_verification(session.fb, session.owner, session.name, meta, data, dry)
        question = "Solicitar a verificação da versão deste efeito publicada na Community?"
    else:
        send = lambda dry: submit(session, meta, data, dry)
        question = "Enviar este efeito para revisão no Verified?"
    if not args.dry_run:
        cli._confirm(args, question)
    result = send(args.dry_run)
    return {"ok": True, "result": result, "submission": meta, "channel": args.channel, **chosen}


def main(argv=None):
    args = cli.parser().parse_args(argv)
    try:
        if args.fn is not cli.cmd_publish:
            raise SdkError("Only the publish command is supported")
        with contextlib.redirect_stdout(sys.stderr):
            result = publish(args)
    except (SdkError, OSError, ValueError, urllib.error.HTTPError) as error:
        result = {"ok": False, "error": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
