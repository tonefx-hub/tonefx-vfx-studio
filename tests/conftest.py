import os
import tempfile

# the studio reads its folders once, when it is imported: point them at a scratch home before any import
_HOME = tempfile.mkdtemp(prefix="tfx-studio-test-")
os.environ["TONEFX_STUDIO_HOME"] = _HOME
os.environ["TONEFX_STUDIO_WORKSPACE"] = os.path.join(_HOME, "workspace")
os.environ["TONEFX_STUDIO_EXTRAS"] = os.path.join(_HOME, "no-extras")
os.environ["TONEFX_STUDIO_FRONTEND"] = os.path.join(_HOME, "no-frontend")
