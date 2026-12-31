"""The knobs of an effect. The SDK declares them in the C source (`static const struct vfx_param params[] = {...}`), so the
studio reads that block into the manifest the screens show, and writes back only what the person edited (cparams.py): flags,
macros such as MIN_MS and tempo links stay as they are in the code."""
from . import cparams

UNITS = list(cparams.UNITS)
MAX_PARAMS = cparams.MAX_PARAMS                      # VFX_MAX_PARAMS in the SDK's vfx_effect.h
_HIDDEN = ("flags", "sync")                          # in the C, but not shown on the screens


class ParamError(Exception):
    pass


def read(source: str) -> list[dict]:
    """the knobs as the screens see them; ParamError when the block is there but cannot be read (code half typed, for example)"""
    try:
        found = cparams.read(source)
    except cparams.Unreadable as e:
        if not cparams.has_knobs(source):
            return []
        raise ParamError(str(e))
    return [{k: v for k, v in p.items() if k not in _HIDDEN} for p in found]


def view(source: str) -> tuple[list[dict], str | None]:
    """(knobs, why they cannot be read): for the screens, which open whatever the code looks like"""
    try:
        return read(source), None
    except ParamError as e:
        return [], str(e)


def validate(params: list[dict]) -> None:
    if len(params) > MAX_PARAMS:
        raise ParamError("an effect has at most %d knobs" % MAX_PARAMS)
    for p in params:
        if not p.get("name"):
            raise ParamError("every knob needs a name")
        if p.get("unit", "NONE") not in UNITS:
            raise ParamError("unit %r is not one of the SDK's" % p.get("unit"))
        try:
            low, high, _, default = (float(p[k]) for k in ("min", "max", "step", "default"))
        except (KeyError, TypeError, ValueError):
            raise ParamError("%s: min, max, step and default must be numbers" % p["name"])
        if not low <= default <= high:
            raise ParamError("%s: the default must be between min and max" % p["name"])


def write(source: str, params: list[dict]) -> str:
    """the source with its params block changed to `params`; the block must already be there"""
    validate(params)
    try:
        return cparams.apply(source, [{k: v for k, v in p.items() if k not in _HIDDEN} for p in params])
    except cparams.Unreadable as e:
        raise ParamError(str(e))
