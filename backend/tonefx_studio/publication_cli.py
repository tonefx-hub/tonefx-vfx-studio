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


def publish(args):
    work = cli.ws.Workspace.find()
    folder = work.effect_dir(args.effect)
    # Downloaded publications keep the SDK's ownership and porting rules.
    if port.origin(folder):
        return cli.cmd_publish(args)[0]
    session = login.session()
    if not session.publish:
        raise SdkError("Esta conta ainda não tem permissão para publicar no marketplace.")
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
    if not args.dry_run:
        cli._confirm(args, "Enviar este efeito para revisão no marketplace?")
    result = submit(session, meta, data, dry=args.dry_run)
    return {"ok": True, "result": result, "submission": meta}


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
