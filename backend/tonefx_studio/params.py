"""The knobs of an effect. The SDK declares them in the C source (`static const struct vfx_param params[] = {...}`), so the
studio reads that block into the manifest the screens show, and writes the block back when the person edits a knob."""
import re

UNITS = ["NONE", "PERCENT", "DB", "MS", "HZ", "DEGREES", "PAN", "KHZ", "S"]
MAX_PARAMS = 15                                      # VFX_MAX_PARAMS in the SDK's vfx_effect.h
_BLOCK = re.compile(r"static\s+const\s+struct\s+vfx_param\s+params\s*\[\s*\]\s*=\s*\{(?P<body>.*?)\n\};", re.S)
_ENTRY = re.compile(r"\{(?P<body>[^{}]*)\}", re.S)
_FIELD = re.compile(r"\.(\w+)\s*=\s*((?:\"(?:\\.|[^\"\\])*\")|[^,}\n]+)")


class ParamError(Exception):
    pass


def _num(text: str) -> float:
    return float(text.strip().rstrip("fF"))


def _str(text: str) -> str:
    return bytes(text[1:-1], "utf-8").decode("unicode_escape") if text.startswith('"') else text


def read(source: str) -> list[dict]:
    m = _BLOCK.search(source)
    if not m:
        return []
    out = []
    for e in _ENTRY.finditer(m.group("body")):
        f = {k: v.strip() for k, v in _FIELD.findall(e.group("body"))}
        unit = f.get("unit", "VFX_NONE").replace("VFX_", "")
        p = {
            "name": _str(f.get("name", '""')),
            "min": _num(f.get("min", "0")), "max": _num(f.get("max", "1")),
            "step": _num(f.get("step", "0.01")), "default": _num(f.get("def", "0")),
            "unit": unit if unit in UNITS else "NONE",
        }
        if "options" in f and f["options"] != "NULL":
            p["options"] = [s for s in _str(f["options"]).split("\0") if s]
        if "suffix" in f and f["suffix"] != "NULL":
            p["suffix"] = _str(f["suffix"])
        out.append(p)
    return out


def _c_float(v: float) -> str:
    s = ("%.6f" % v).rstrip("0")
    return (s + "0" if s.endswith(".") else s) + "f"


def _entry(p: dict) -> str:
    fields = [
        '.name = "%s"' % str(p["name"]).replace("\\", "\\\\").replace('"', '\\"'),
        ".min = %s" % _c_float(float(p["min"])), ".max = %s" % _c_float(float(p["max"])),
        ".step = %s" % _c_float(float(p["step"])), ".def = %s" % _c_float(float(p["default"])),
        ".unit = VFX_%s" % (p.get("unit") or "NONE"),
    ]
    if p.get("options"):
        fields.append('.options = "%s"' % "\\0".join(s.replace('"', '\\"') for s in p["options"]) + "\\0")
    if p.get("suffix"):
        fields.append('.suffix = "%s"' % str(p["suffix"]).replace('"', '\\"'))
    return "    { " + ", ".join(fields) + " },"


def validate(params: list[dict]) -> None:
    if len(params) > MAX_PARAMS:
        raise ParamError("an effect has at most %d knobs" % MAX_PARAMS)
    for p in params:
        if not p.get("name"):
            raise ParamError("every knob needs a name")
        if p.get("unit", "NONE") not in UNITS:
            raise ParamError("unit %r is not one of the SDK's" % p.get("unit"))
        if not p["min"] <= p["default"] <= p["max"]:
            raise ParamError("%s: the default must be between min and max" % p["name"])


def write(source: str, params: list[dict]) -> str:
    """the source with its params block replaced by `params`; the block must already be there"""
    validate(params)
    m = _BLOCK.search(source)
    if not m:
        raise ParamError("the source has no `static const struct vfx_param params[] = {...};` block")
    body = "\n" + "\n".join(_entry(p) for p in params) + "\n"
    return source[:m.start("body")] + body + source[m.end("body"):]
