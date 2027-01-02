"""The version and the changelog agree, so a release can be made from them (RELEASING.md)."""
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("release_notes", Path(__file__).resolve().parents[1] / "scripts" / "release_notes.py")
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)


def test_the_current_version_has_notes():
    package, module = release.versions()
    assert package == module
    text = release.notes("v" + package)
    assert "## [" not in text
    assert release.notes("v%s-rc1" % package)


def test_a_version_that_is_not_ready_is_refused():
    with pytest.raises(ValueError):
        release.notes("v99.0.0")
