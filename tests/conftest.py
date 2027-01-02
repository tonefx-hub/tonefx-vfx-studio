import os
import tempfile

# the studio reads its folders once, when it is imported: point them at a scratch home before any import
_HOME = tempfile.mkdtemp(prefix="tfx-studio-test-")
os.environ["TONEFX_STUDIO_HOME"] = _HOME
os.environ["TONEFX_STUDIO_WORKSPACE"] = os.path.join(_HOME, "workspace")
os.environ["TONEFX_STUDIO_EXTRAS"] = os.path.join(_HOME, "no-extras")
os.environ["TONEFX_STUDIO_FRONTEND"] = os.path.join(_HOME, "no-frontend")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def mcp_can_start_again():
    """the MCP session manager starts once per process; more than one test starts the whole app"""
    from tonefx_studio import mcp
    mcp.server.session_manager._has_started = False
