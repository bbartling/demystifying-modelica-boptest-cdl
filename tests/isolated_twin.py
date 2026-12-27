"""Keep every test away from a real twin: import this before twin_server.

It points the model store at a new temporary folder for this test process and drops settings of a server that may be
running on the same computer. A test may still set its own paths.
"""
import atexit
import os
import tempfile

_folder = tempfile.TemporaryDirectory(prefix="twin-tests-")
atexit.register(_folder.cleanup)
os.environ["TWIN_MODEL_DB"] = os.path.join(_folder.name, "models.db")
for _name in ("TWIN_DB", "TWIN_API_KEY", "TWIN_URL"):
    os.environ.pop(_name, None)
