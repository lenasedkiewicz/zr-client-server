"""Tests for the first-start admin setup and account roles."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from admin_setup import ensure_admin
from config import ROLE_ADMIN, ROLE_USER
from users import StorageError, UserExistsError, UserStore


def answers(*values):
    """Return a fake prompt function that replies with ``values`` in order."""
    replies = iter(values)
    return lambda prompt="": next(replies)


class StoreTestCase(unittest.TestCase):
    """A fresh users file per test, and helpers to run the setup. Holds no tests itself."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp_dir.name, "users.json")
        self.store = UserStore(self.path, iterations=1_000)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def run_setup(self, usernames, passwords, interactive=True):
        """Run ``ensure_admin`` with scripted answers and its output hidden."""
        with contextlib.redirect_stdout(io.StringIO()):
            return ensure_admin(
                self.store,
                ask_username=answers(*usernames),
                ask_password=answers(*passwords),
                interactive=interactive,
            )

    def saved_role(self, username):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)[username]["role"]


class EnsureAdminTest(StoreTestCase):

    def test_creates_admin_when_none_exists(self):
        created = self.run_setup(["root"], ["secret123", "secret123"])
        self.assertEqual(created, "root")
        self.assertTrue(self.store.has_admin())
        self.assertEqual(self.saved_role("root"), ROLE_ADMIN)
        self.assertTrue(self.store.verify_password("root", "secret123"))

    def test_does_nothing_when_admin_exists(self):
        self.store.create_user("root", "secret123", role=ROLE_ADMIN)
        # No answers: any prompt would raise StopIteration.
        self.assertIsNone(self.run_setup([], [], interactive=False))

    def test_asks_again_after_password_mismatch(self):
        created = self.run_setup(["root", "root"], ["secret123", "other1234", "secret123", "secret123"])
        self.assertEqual(created, "root")

    def test_asks_again_after_invalid_username(self):
        created = self.run_setup(["x", "root"], ["secret123"] * 4)
        self.assertEqual(created, "root")

    def test_asks_again_after_an_unencodable_password(self):
        # What getpass returns on Windows for an emoji: two halves that UTF-8 can't encode.
        emoji = "secret12" + chr(0xD83D) + chr(0xDE00)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            created = ensure_admin(
                self.store,
                ask_username=answers("root", "root"),
                ask_password=answers(emoji, emoji, "secret123", "secret123"),
                interactive=True,
            )
        self.assertEqual(created, "root")
        self.assertIn("Password contains a character that can't be used", output.getvalue())
        self.assertNotIn("codec", output.getvalue())

    def test_existing_user_name_is_not_promoted(self):
        self.store.create_user("alice", "secret123")
        created = self.run_setup(["alice", "root"], ["secret123"] * 4)
        self.assertEqual(created, "root")
        self.assertEqual(self.saved_role("alice"), ROLE_USER)

    def test_refuses_without_terminal(self):
        with self.assertRaises(RuntimeError):
            self.run_setup([], [], interactive=False)
        self.assertFalse(self.store.has_admin())

    def test_store_still_refuses_a_taken_name(self):
        # Only the server's reply hides it. The operator at the terminal is trusted, and
        # admin_setup catches the error as a ValueError and shows its message.
        self.store.create_user("alice", "secret123")
        with self.assertRaises(UserExistsError) as caught:
            self.store.create_user("alice", "other-pass1")
        self.assertIsInstance(caught.exception, ValueError)
        self.assertIn("already exists", str(caught.exception))

    def test_failed_save_ends_the_setup_without_asking_again(self):
        os.mkdir(self.path + ".tmp")
        # One set of answers only: asking again would raise StopIteration, not StorageError.
        with self.assertRaises(StorageError):
            self.run_setup(["root"], ["secret123", "secret123"])
        self.assertFalse(self.store.has_admin())

    def test_failed_create_is_undone_in_memory(self):
        os.mkdir(self.path + ".tmp")  # the save can't create its temporary file
        with self.assertRaises(StorageError) as caught:
            self.store.create_user("alice", "secret123")
        self.assertNotIn("alice", self.store.users)
        self.assertIsInstance(caught.exception.__cause__, OSError)
        # Not a ValueError: the server turns those into replies, and this message names a path.
        self.assertNotIsInstance(caught.exception, ValueError)

    def test_register_creates_regular_user(self):
        self.store.create_user("alice", "secret123")
        self.assertEqual(self.saved_role("alice"), ROLE_USER)
        self.assertFalse(self.store.has_admin())

    def test_record_without_role_is_not_admin(self):
        # users.json written before step 13 has no "role" field.
        self.store.create_user("old", "secret123")
        del self.store.users["old"]["role"]
        self.assertFalse(self.store.has_admin())


class SuperadminTest(StoreTestCase):
    """The first admin is protected (plan 002, task 1.2); older files get it marked at start."""

    def saved(self, username):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)[username]

    def write_old_file(self, *accounts):
        """Create accounts the way a users.json from before this task has them: no flag."""
        for username, role in accounts:
            self.store.create_user(username, "secret123", role=role)
        self.store = UserStore(self.path, iterations=1_000)  # as the next start loads it

    def test_new_first_admin_is_protected(self):
        self.run_setup(["root"], ["secret123", "secret123"])
        self.assertIs(self.saved("root")["protected"], True)
        self.assertTrue(self.store.is_protected("root"))

    def test_regular_user_has_no_flag(self):
        self.store.create_user("alice", "secret123")
        self.assertNotIn("protected", self.saved("alice"))
        self.assertFalse(self.store.is_protected("alice"))

    def test_old_file_gets_its_admin_marked_without_a_prompt(self):
        self.write_old_file(("alice", ROLE_USER), ("root", ROLE_ADMIN))
        self.assertIsNone(self.run_setup([], [], interactive=False))  # any prompt would raise
        self.assertIs(self.saved("root")["protected"], True)
        self.assertNotIn("protected", self.saved("alice"))

    def test_several_unmarked_admins_mark_only_the_first(self):
        self.write_old_file(("first", ROLE_ADMIN), ("alice", ROLE_USER), ("second", ROLE_ADMIN))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            ensure_admin(self.store, interactive=False)
        self.assertTrue(self.store.is_protected("first"))
        self.assertFalse(self.store.is_protected("second"))
        self.assertIn("first", output.getvalue())  # the operator is told which one

    def test_marking_is_done_once(self):
        self.run_setup(["root"], ["secret123", "secret123"])
        with mock.patch.object(UserStore, "_save") as save:
            self.assertIsNone(self.store.mark_superadmin())
        save.assert_not_called()

    def test_only_true_on_an_admin_counts_as_protected(self):
        # Deny by default: a value that isn't exactly true, or a flag on a user, grants nothing.
        self.store.create_user("root", "secret123", role=ROLE_ADMIN)
        self.store.create_user("alice", "secret123")
        for value in ("true", 1, None, [True], {"yes": True}):
            with self.subTest(value=value):
                self.store.users["root"]["protected"] = value
                self.assertFalse(self.store.is_protected("root"))
        self.store.users["alice"]["protected"] = True
        self.assertFalse(self.store.is_protected("alice"))
        self.assertFalse(self.store.is_protected("nobody"))
        self.assertFalse(self.store.is_protected(None))

    def test_failed_mark_ends_the_setup(self):
        self.write_old_file(("root", ROLE_ADMIN),)
        os.mkdir(self.path + ".tmp")
        with self.assertRaises(StorageError):
            self.run_setup([], [], interactive=False)

    def test_failed_mark_leaves_the_record_as_it_was(self):
        self.write_old_file(("root", ROLE_ADMIN),)
        self.store.users["root"]["protected"] = "yes"
        before = dict(self.store.users["root"])
        os.mkdir(self.path + ".tmp")
        with self.assertRaises(StorageError):
            self.store.mark_superadmin()
        self.assertEqual(self.store.users["root"], before)
        self.assertFalse(self.store.is_protected("root"))

    def test_odd_flag_on_the_only_admin_is_replaced(self):
        self.write_old_file(("root", ROLE_ADMIN),)
        self.store.users["root"]["protected"] = "yes"
        self.assertEqual(self.store.mark_superadmin(), "root")
        self.assertIs(self.saved("root")["protected"], True)


if __name__ == "__main__":
    unittest.main()
