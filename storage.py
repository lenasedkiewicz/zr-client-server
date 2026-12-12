"""Saving a store's data to disk: the atomic, owner-only JSON write every store shares.

One copy on purpose: the steps that keep a file whole and private (a temporary file created
with the final mode, ``os.replace``, clean-up on failure) must not drift apart between stores.
"""

import contextlib
import json
import os

from config import ENCODING


class StorageError(Exception):
    """A store's file couldn't be written, so the file still holds the data from before.

    What happened in memory depends on the method that raised it, and its docstring says so:
    most undo their change, ``MessageStore.forget_user`` deliberately doesn't. Raised for any
    ``OSError`` while saving (a read-only file or folder, a full disk), which stays available
    as ``__cause__``. Deliberately not a ``ValueError``: the server turns a
    ``ValueError``'s message into a reply, and this message names a file path.
    """


def write_json_atomic(path, data, mode):
    """Write ``data`` as indented JSON to ``path``; raise ``StorageError`` if that fails.

    The data goes to ``path + ".tmp"`` first, which then replaces ``path``, so a crash
    mid-write never leaves a half-written file behind. On any failure, Ctrl+C included, the
    temporary file is deleted: it holds the same private data as the real one.
    """
    tmp_path = path + ".tmp"
    try:
        # Create the file with ``mode`` (owner-only) from the start, so its data is never
        # readable by other users, not even briefly. On Windows this only sets the read-only
        # flag; access there is governed by ACLs. The umask can only remove bits.
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        # From here on the temporary file is ours to clean up, after Ctrl+C too.
        try:
            with os.fdopen(fd, "w", encoding=ENCODING) as f:
                json.dump(data, f, indent=2)
            os.replace(tmp_path, path)
        except BaseException:
            # The with block has closed the file; Windows can't delete an open one. Best
            # effort: if this fails too, the first error is still the one to report.
            with contextlib.suppress(OSError):
                os.remove(tmp_path)
            raise
    except OSError as error:
        raise StorageError(f"Could not save {path}: {error}") from error
