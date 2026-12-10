"""Tests for the shared atomic write: a failed save leaves the old file and no temporary file."""

import errno
import json
import os
import tempfile
import unittest
from unittest import mock

from storage import StorageError, write_json_atomic

MODE = 0o600


class WriteJsonAtomicTest(unittest.TestCase):
    """A failed save must not leave its temporary file: it holds the same private data."""

    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.path = os.path.join(tmp_dir.name, "data.json")
        self.tmp_path = self.path + ".tmp"

    def save_first_version(self):
        """Write a first version and return the file's bytes, to check later they didn't change."""
        write_json_atomic(self.path, {"version": 1}, MODE)
        with open(self.path, "rb") as f:
            return f.read()

    def assert_file_unchanged(self, before):
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_writes_the_data_as_json(self):
        write_json_atomic(self.path, {"name": "zażółć"}, MODE)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"name": "zażółć"})
        self.assertFalse(os.path.exists(self.tmp_path))

    def test_failed_swap_leaves_no_temporary_file(self):
        # A real failure on Windows and Linux alike: a file can't replace a folder.
        os.mkdir(self.path)
        with self.assertRaises(StorageError) as caught:
            write_json_atomic(self.path, {}, MODE)
        self.assertIn(self.path, str(caught.exception))
        self.assertFalse(os.path.exists(self.tmp_path))

    def test_failed_write_leaves_no_temporary_file(self):
        before = self.save_first_version()
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch("storage.json.dump", side_effect=full):
            with self.assertRaises(StorageError) as caught:
                write_json_atomic(self.path, {"version": 2}, MODE)
        self.assertIs(caught.exception.__cause__, full)
        self.assertFalse(os.path.exists(self.tmp_path))
        self.assert_file_unchanged(before)

    def test_interrupted_write_leaves_no_temporary_file(self):
        # Ctrl+C isn't an Exception, so "except OSError" alone would miss it.
        before = self.save_first_version()
        with mock.patch("storage.json.dump", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                write_json_atomic(self.path, {"version": 2}, MODE)
        self.assertFalse(os.path.exists(self.tmp_path))
        self.assert_file_unchanged(before)

    def test_failed_clean_up_does_not_hide_the_first_error(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch("storage.json.dump", side_effect=full), \
                mock.patch("storage.os.remove", side_effect=PermissionError) as remove:
            with self.assertRaises(StorageError) as caught:
                write_json_atomic(self.path, {}, MODE)
        remove.assert_called_once_with(self.tmp_path)
        self.assertIs(caught.exception.__cause__, full)

    def test_temporary_file_that_cant_be_opened_is_not_deleted(self):
        # The save didn't create it, so it isn't the save's to delete.
        with mock.patch("storage.os.open", side_effect=PermissionError), \
                mock.patch("storage.os.remove") as remove:
            with self.assertRaises(StorageError):
                write_json_atomic(self.path, {}, MODE)
        remove.assert_not_called()

    def test_temporary_file_is_created_with_the_given_mode(self):
        with mock.patch("storage.os.open", wraps=os.open) as opened:
            write_json_atomic(self.path, {}, MODE)
        self.assertEqual(opened.call_args.args[2], MODE)


if __name__ == "__main__":
    unittest.main()
