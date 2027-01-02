#!/usr/bin/env python3
"""Print the release notes of a tag: its section of CHANGELOG.md. Refuses a version that is not ready.

    python scripts/release_notes.py v0.2.0          (v0.2.0-rc1, a pre-release, uses the section of 0.2.0)
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = "https://github.com/tonefx-hub/tonefx-vfx-studio/blob/%s/"


def _read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def versions():
    """the version as pyproject.toml and as the package say it"""
    return (re.search(r'^version = "(.+)"$', _read("pyproject.toml"), re.M)[1],
            re.search(r'^__version__ = "(.+)"$', _read("backend/tonefx_studio/__init__.py"), re.M)[1])


def notes(tag):
    version = tag.removeprefix("v").split("-")[0]
    if versions() != (version, version):
        raise ValueError("pyproject.toml and __init__.py say %s and %s, not %s" % (*versions(), version))
    found = re.search(r"^## \[%s\] - \d{4}-\d\d-\d\d\n(.*?)(?=^## |^\[|\Z)" % re.escape(version), _read("CHANGELOG.md"), re.M | re.S)
    if not found or not found[1].strip():
        raise ValueError("CHANGELOG.md has no dated section with text for %s" % version)
    # a link to a file of the repository does not work from the release page
    return re.sub(r"\]\((?!https?://|#)", lambda _: "](" + FILES % tag, found[1]).strip() + "\n"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.stdout.write(notes(sys.argv[1]))
    except ValueError as e:
        sys.exit(str(e))
