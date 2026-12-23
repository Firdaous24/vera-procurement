"""Test package.

Point the application at a throwaway database before any module is imported, so
that running the suite never touches the working database.
"""

import atexit
import os
import shutil
import tempfile

_directory = tempfile.mkdtemp(prefix="workspace-tests-")
atexit.register(shutil.rmtree, _directory, ignore_errors=True)
os.environ["EVA_DATABASE_PATH"] = os.path.join(_directory, "default.db")
