"""Tests for the users file: loading a broken one, a failed save, and changing a role."""

import errno
import json
import os
import tempfile
import unittest
from unittest import mock

from config import MAX_PBKDF2_ITERATIONS, ROLE_ADMIN, ROLE_USER
from users import StorageError, UserStore, UsersFileError


class LoadUsersFileTest(unittest.TestCase):
    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.path = os.path.join(tmp_dir.name, "users.json")

    def write(self, data):
        with open(self.path, "wb") as f:
            f.write(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))

    def valid_record(self):
        store = UserStore(self.path + ".source", iterations=1_000)
        store.create_user("root", "secret123", role=ROLE_ADMIN)
        return dict(store.users["root"])

    def test_missing_file_means_no_accounts(self):
        self.assertEqual(UserStore(self.path).users, {})

    def test_valid_file_loads(self):
        self.write({"root": self.valid_record()})
        store = UserStore(self.path, iterations=1_000)
        self.assertTrue(store.verify_password("root", "secret123"))

    def test_role_and_protected_are_not_checked_on_load(self):
        # Odd values grant nothing (deny by default) and `users` shows them as stored.
        record = self.valid_record()
        record.update(role="Admin", protected="yes")
        self.write({"root": record})
        self.assertEqual(UserStore(self.path).users["root"]["role"], "Admin")

    def test_broken_file_is_refused_with_a_message(self):
        record = self.valid_record()
        cases = {
            "invalid JSON": b'{"bob": ',
            "not UTF-8": b"\xff\xfe{}",
            "empty file": b"",
            "a list at the top": [],
            "a record that is a string": {"bob": "oops"},
            "a record without hash": {"bob": {k: v for k, v in record.items() if k != "hash"}},
            "a salt that isn't hex": {"bob": {**record, "salt": "zz"}},
            "a hash that isn't a string": {"bob": {**record, "hash": 42}},
            "iterations as text": {"bob": {**record, "iterations": "1000"}},
            "iterations true": {"bob": {**record, "iterations": True}},
            "iterations zero": {"bob": {**record, "iterations": 0}},
            "iterations over the limit": {
                "bob": {**record, "iterations": MAX_PBKDF2_ITERATIONS + 1},
            },
            # Too big for the C code behind pbkdf2_hmac: an OverflowError at login.
            "iterations that overflow": {"bob": {**record, "iterations": 2**31}},
            # Valid JSON, but json.load runs out of stack: a RecursionError, not a ValueError.
            "nesting too deep to parse": b"[" * 100_000 + b"]" * 100_000,
            # Python 3.13 loads 1500 levels, then can't save them: json.dump with an indent
            # recurses in Python, where the limit is lower. Flat records rule out any depth.
            # Python 3.10 can't even load them, so the error names the account only on some.
            "nesting too deep to save": (
                json.dumps({"bob": {**record, "x": "DEEP"}})
                .replace('"DEEP"', "[" * 1_500 + "]" * 1_500).encode("utf-8")
            ),
            "a record with a list": {"bob": {**record, "role": ["admin"]}},
            "a record with an object": {"bob": {**record, "extra": {}}},
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.write(data)
                with self.assertRaises(UsersFileError) as caught:
                    UserStore(self.path)
                self.assertIn("users.json", str(caught.exception))
                if name.startswith("a record") or name.startswith(("a salt", "a hash", "iter")):
                    self.assertIn("'bob'", str(caught.exception))  # names the bad account

    def test_iterations_at_the_limit_load(self):
        # The limit itself is allowed. Only loaded: a login at the limit takes seconds.
        self.write({"root": {**self.valid_record(), "iterations": MAX_PBKDF2_ITERATIONS}})
        self.assertEqual(UserStore(self.path).users["root"]["iterations"], MAX_PBKDF2_ITERATIONS)

    def test_unreadable_file_is_refused_with_a_message(self):
        os.mkdir(self.path)  # a folder where the file should be: open() fails with an OSError
        with self.assertRaises(UsersFileError) as caught:
            UserStore(self.path)
        self.assertIsInstance(caught.exception.__cause__, OSError)


class FailedSaveTest(unittest.TestCase):
    """A failed save must not leave its temporary file, which holds every password hash."""

    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.path = os.path.join(tmp_dir.name, "users.json")
        self.tmp_path = self.path + ".tmp"
        self.store = UserStore(self.path, iterations=1_000)

    def save_one_account(self):
        """Create root and return the file's bytes, to check later that they didn't change."""
        self.store.create_user("root", "secret123")
        with open(self.path, "rb") as f:
            return f.read()

    def assert_file_unchanged(self, before):
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_failed_swap_leaves_no_temporary_file(self):
        # A real failure on Windows and Linux alike: a file can't replace a folder.
        os.mkdir(self.path)
        with self.assertRaises(StorageError):
            self.store.create_user("alice", "secret123")
        self.assertFalse(os.path.exists(self.tmp_path))

    def test_failed_write_leaves_no_temporary_file(self):
        before = self.save_one_account()
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch("users.json.dump", side_effect=full):
            with self.assertRaises(StorageError) as caught:
                self.store.create_user("alice", "secret123")
        self.assertIs(caught.exception.__cause__, full)
        self.assertFalse(os.path.exists(self.tmp_path))
        self.assert_file_unchanged(before)

    def test_interrupted_write_leaves_no_temporary_file(self):
        # Ctrl+C isn't an Exception, so "except OSError" alone would miss it.
        before = self.save_one_account()
        with mock.patch("users.json.dump", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.store.create_user("alice", "secret123")
        self.assertFalse(os.path.exists(self.tmp_path))
        self.assert_file_unchanged(before)

    def test_failed_clean_up_does_not_hide_the_first_error(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch("users.json.dump", side_effect=full), \
                mock.patch("users.os.remove", side_effect=PermissionError) as remove:
            with self.assertRaises(StorageError) as caught:
                self.store.create_user("alice", "secret123")
        remove.assert_called_once_with(self.tmp_path)
        self.assertIs(caught.exception.__cause__, full)

    def test_temporary_file_that_cant_be_opened_is_not_deleted(self):
        # The save didn't create it, so it isn't the save's to delete.
        with mock.patch("users.os.open", side_effect=PermissionError), \
                mock.patch("users.os.remove") as remove:
            with self.assertRaises(StorageError):
                self.store.create_user("alice", "secret123")
        remove.assert_not_called()


class PromoteTest(unittest.TestCase):
    """What ``promote`` writes to the file; who may call it is tested in ``test_server``."""

    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.path = os.path.join(tmp_dir.name, "users.json")
        self.store = UserStore(self.path, iterations=1_000)
        self.store.create_user("bob", "secret123")

    def test_promotion_is_saved_and_changes_only_the_role(self):
        before = dict(self.store.users["bob"])
        self.store.promote("bob")
        saved = UserStore(self.path, iterations=1_000)  # as the next start loads it
        self.assertEqual(saved.users["bob"], {**before, "role": ROLE_ADMIN})
        self.assertTrue(saved.verify_password("bob", "secret123"))
        self.assertFalse(saved.is_protected("bob"))

    def test_record_without_a_role_is_a_user(self):
        del self.store.users["bob"]["role"]  # a file from before step 13
        self.store.promote("bob")
        self.assertEqual(self.store.role_of("bob"), ROLE_ADMIN)

    def test_stray_protected_flag_does_not_make_a_superadmin(self):
        # Harmless on a user, but an admin with the flag is the superadmin.
        self.store.users["bob"]["protected"] = True
        self.store.promote("bob")
        self.assertEqual(self.store.role_of("bob"), ROLE_ADMIN)
        self.assertFalse(self.store.is_protected("bob"))

    def test_unknown_role_is_not_promoted(self):
        for role in ("Admin", "superadmin", "", None):
            with self.subTest(role=role):
                self.store.users["bob"]["role"] = role
                with self.assertRaisesRegex(ValueError, "only a regular user"):
                    self.store.promote("bob")
                self.assertEqual(self.store.role_of("bob"), role)

    def test_failed_save_is_undone(self):
        self.store.users["bob"]["protected"] = True  # the undo must bring this back too
        before = dict(self.store.users["bob"])
        os.mkdir(self.path + ".tmp")  # every save fails
        with self.assertRaises(StorageError):
            self.store.promote("bob")
        self.assertEqual(self.store.users["bob"], before)
        self.assertEqual(self.store.role_of("bob"), ROLE_USER)


class DemoteTest(unittest.TestCase):
    """What ``demote`` writes to the file; who may call it is tested in ``test_server``."""

    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.path = os.path.join(tmp_dir.name, "users.json")
        self.store = UserStore(self.path, iterations=1_000)
        self.store.create_user("root", "secret123", role=ROLE_ADMIN, protected=True)
        self.store.create_user("bob", "secret123", role=ROLE_ADMIN)

    def test_demotion_is_saved_and_changes_only_the_role(self):
        before = dict(self.store.users["bob"])
        self.store.demote("bob")
        saved = UserStore(self.path, iterations=1_000)  # as the next start loads it
        self.assertEqual(saved.users["bob"], {**before, "role": ROLE_USER})
        self.assertTrue(saved.verify_password("bob", "secret123"))

    def test_stray_protected_value_is_dropped(self):
        # Only true marks the superadmin; anything else is noise a user record doesn't need.
        self.store.users["bob"]["protected"] = "true"
        self.store.demote("bob")
        self.assertNotIn("protected", self.store.users["bob"])
        self.assertEqual(self.store.role_of("bob"), ROLE_USER)

    def test_superadmin_is_not_demoted(self):
        with self.assertRaisesRegex(ValueError, "The superadmin can't be demoted"):
            self.store.demote("root")
        self.assertTrue(self.store.is_protected("root"))

    def test_only_an_admin_is_demoted(self):
        self.store.create_user("carol", "secret123")
        for role in (ROLE_USER, "Admin", "superadmin", "", None):
            with self.subTest(role=role):
                self.store.users["carol"]["role"] = role
                with self.assertRaisesRegex(ValueError, "carol is not an admin"):
                    self.store.demote("carol")
                self.assertEqual(self.store.role_of("carol"), role)
        del self.store.users["carol"]["role"]  # a file from before step 13: a user
        with self.assertRaisesRegex(ValueError, "carol is not an admin"):
            self.store.demote("carol")

    def test_unknown_name_is_refused(self):
        for name in ("nobody", "BOB", None, ["bob"], {"bob": 1}):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "No such user"):
                    self.store.demote(name)

    def test_failed_save_is_undone(self):
        self.store.users["bob"]["protected"] = False  # the undo must bring this back too
        before = dict(self.store.users["bob"])
        os.mkdir(self.path + ".tmp")  # every save fails
        with self.assertRaises(StorageError):
            self.store.demote("bob")
        self.assertEqual(self.store.users["bob"], before)


class RemoveTest(unittest.TestCase):
    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.path = os.path.join(tmp_dir.name, "users.json")
        self.store = UserStore(self.path, iterations=1_000)
        self.store.create_user("root", "secret123", role=ROLE_ADMIN, protected=True)
        self.store.create_user("bob", "secret123")
        self.store.create_user("carol", "secret123")

    def test_removal_is_saved_and_keeps_the_others(self):
        self.store.remove("bob")
        saved = UserStore(self.path, iterations=1_000)  # as the next start loads it
        self.assertEqual(list(saved.users), ["root", "carol"])
        self.assertFalse(saved.verify_password("bob", "secret123"))

    def test_record_without_a_role_is_a_user(self):
        del self.store.users["bob"]["role"]  # a file from before step 13
        self.store.remove("bob")
        self.assertNotIn("bob", self.store.users)

    def test_admins_are_not_removed(self):
        self.store.create_user("boss", "secret123", role=ROLE_ADMIN)
        for name in ("root", "boss"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "Admins can't be removed"):
                    self.store.remove(name)
                self.assertEqual(self.store.role_of(name), ROLE_ADMIN)

    def test_unknown_role_is_not_removed(self):
        for role in ("Admin", "superadmin", "", None):
            with self.subTest(role=role):
                self.store.users["bob"]["role"] = role
                with self.assertRaisesRegex(ValueError, "only a regular user can be removed"):
                    self.store.remove("bob")
                self.assertIn("bob", self.store.users)

    def test_unknown_name_is_refused(self):
        for name in ("nobody", "BOB", None, ["bob"], {"bob": 1}):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "No such user"):
                    self.store.remove(name)
        self.assertEqual(list(self.store.users), ["root", "bob", "carol"])

    def test_failed_save_is_undone_in_place(self):
        before = json.dumps(self.store.users)
        os.mkdir(self.path + ".tmp")  # every save fails
        with self.assertRaises(StorageError):
            self.store.remove("bob")
        # Same records in the same order: bob isn't moved to the end.
        self.assertEqual(json.dumps(self.store.users), before)
        self.assertTrue(self.store.verify_password("bob", "secret123"))


if __name__ == "__main__":
    unittest.main()
