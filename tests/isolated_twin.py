"""Keep every test away from a real twin: import this before twin_server.

It points the model store at a new temporary folder for this test process and drops settings of a server that may be
running on the same computer. A test may still set its own paths.

That folder is also the temporary folder of this process and of every program it starts. Some tests kill a program on
purpose, which then can not remove what it made. This process removes it at the end.
"""
import atexit
import os
import tempfile

import energyplus_root  # noqa: F401  (one EnergyPlus for guards and service)

_folder = tempfile.TemporaryDirectory(prefix="twin-tests-", ignore_cleanup_errors=True)
atexit.register(_folder.cleanup)
tempfile.tempdir = _folder.name
for _name in ("TMPDIR", "TEMP", "TMP"):
    os.environ[_name] = _folder.name
os.environ["TWIN_MODEL_DB"] = os.path.join(_folder.name, "models.db")
for _name in ("TWIN_DB", "TWIN_API_KEY", "TWIN_URL"):
    os.environ.pop(_name, None)
