"""The few places where Windows differs from the Linux the pipeline grew up on.

The desktop app (`curling_score.desktop`) runs the pipeline on Windows, under
``pythonw`` with no console. Two things bite there and nowhere else:

- Every console child (ffmpeg) opens a console window of its own unless told
  not to. :data:`NO_WINDOW` is the ``Popen`` keyword that says so; on Linux it
  is empty.
- A file just written can be held open for a moment by an antivirus scanner or
  the search indexer, and renaming over it then fails with ``PermissionError``.
  :func:`replace` is ``os.replace`` that waits that moment out.
"""
from __future__ import annotations

import os
import time

# subprocess.CREATE_NO_WINDOW, which only exists on Windows.
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}

REPLACE_ATTEMPTS = 5
REPLACE_WAIT_S = 0.2


def replace(src, dst, *, attempts: int = REPLACE_ATTEMPTS, wait_s: float = REPLACE_WAIT_S,
            sleep=time.sleep) -> None:
    """``os.replace(src, dst)``, retried for a second or so on ``PermissionError``."""
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt + 1 >= attempts:
                raise
            sleep(wait_s)
