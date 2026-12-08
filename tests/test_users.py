"""Tests for loading the users file: a broken file is refused with a clear message."""

import json
import os
import tempfile
import unittest

from config import MAX_PBKDF2_ITERATIONS, ROLE_ADMIN
from users import UserStore, UsersFileError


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
            "a record with a deep field": (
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


if __name__ == "__main__":
    unittest.main()
