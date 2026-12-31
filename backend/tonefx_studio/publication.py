"""Publication form data, shared with the SDK's publish.json and cover.webp."""
import base64
import binascii
import json
import math
import re
from urllib.parse import urlsplit, parse_qs

from . import projects

COVER_MAX = 100 * 1024
VIDEO = re.compile(r"^[A-Za-z0-9_-]{11}$")


def youtube_id(value: str) -> str:
    value = value.strip()
    if not value or VIDEO.fullmatch(value):
        return value
    try:
        url = urlsplit(value if "://" in value else "https://" + value)
        if url.scheme not in {"http", "https"}:
            raise ValueError()
        parts = url.path.strip("/").split("/")
        if url.hostname == "youtu.be":
            video = parts[0]
        elif url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"}:
            video = parse_qs(url.query).get("v", [""])[0] if parts[0] == "watch" else parts[1] if len(parts) > 1 and parts[0] in {"shorts", "embed", "live", "v"} else ""
        else:
            video = ""
        if VIDEO.fullmatch(video):
            return video
    except ValueError:
        pass
    raise ValueError("O vídeo precisa ser um endereço válido do YouTube.")


def cover_bytes(value: str | None) -> bytes | None:
    if value is None:
        return None
    try:
        prefix, encoded = value.split(",", 1)
        if prefix != "data:image/webp;base64" or len(encoded) > (COVER_MAX + 2) // 3 * 4:
            raise ValueError()
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > COVER_MAX or len(raw) < 20 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP" or raw[12:16] not in (b"VP8 ", b"VP8L", b"VP8X"):
            raise ValueError()
        if int.from_bytes(raw[4:8], "little") + 8 != len(raw):
            raise ValueError()
        return raw
    except (ValueError, binascii.Error):
        raise ValueError("Anexe uma imagem WebP válida de até 100 KB.") from None


def load(pid: str) -> dict:
    folder = projects.folder(pid)
    try:
        data = json.loads((folder / "publish.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    data = {**{"channel": "community", "description": "", "price": 0, "license": None, "video": "", "knob_defaults": True, "tested_on_device": False}, **data}
    data["promo_price"] = data.pop("promoPrice", None)
    cover = folder / "cover.webp"
    data["cover"] = "data:image/webp;base64," + base64.b64encode(cover.read_bytes()).decode() if cover.is_file() and not cover.is_symlink() and cover.stat().st_size <= COVER_MAX else None
    return data


def validate_promo(price: float, promo: float | None):
    if promo is not None and (not math.isfinite(promo) or not 0 < round(promo, 2) < round(price, 2)):
        raise ValueError("O preço com desconto deve ser maior que zero e menor que o preço normal.")


def validate(details: dict):
    from tonefx_vfx.package import LICENSES
    if details.get("license") and details["license"] not in LICENSES:
        raise ValueError("Escolha uma licença válida para o código.")
    validate_promo(details.get("price", 0), details.get("promo_price"))
    return youtube_id(details.get("video") or ""), cover_bytes(details.get("cover"))


def save(pid: str, details: dict):
    video, picture = validate(details)
    folder = projects.folder(pid)
    path = folder / "publish.json"
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        previous = {}
    fields = {key: details[key] for key in ("channel", "description", "price", "license", "knob_defaults", "tested_on_device") if key in details}
    fields["video"] = video
    promo = details.get("promo_price")
    fields["promoPrice"] = round(promo, 2) if promo is not None else None
    path.write_text(json.dumps({**previous, **fields}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    cover = folder / "cover.webp"
    if cover.is_symlink():
        cover.unlink()
    if picture is None:
        cover.unlink(missing_ok=True)
    else:
        cover.write_bytes(picture)
