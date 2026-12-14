"""Accounts over a real connection: register, login, logout and the login lockout."""

import json
import os
import stat
import unittest

from config import ENCODING, ROLE_USER, USERS_FILE_MODE
from tests.support import NetworkTestCase
from users import UserStore


class AccountsOverNetworkTest(NetworkTestCase):
    def test_register(self):
        response = self.register()
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["command"], "register")

    def test_register_stores_hash_not_password(self):
        self.register(password="secret123")
        with open(self.users_path, encoding=ENCODING) as f:
            content = f.read()
        self.assertNotIn("secret123", content)
        record = json.loads(content)["alice"]
        self.assertEqual(set(record), {"salt", "hash", "iterations", "role"})
        self.assertEqual(record["role"], ROLE_USER)
        self.assertTrue(self.server.users.verify_password("alice", "secret123"))
        self.assertFalse(self.server.users.verify_password("alice", "wrong-pass"))

    def test_register_same_password_gives_different_hashes(self):
        self.register("alice", "secret123")
        self.register("bob", "secret123")
        users = self.server.users.users
        self.assertNotEqual(users["alice"]["hash"], users["bob"]["hash"])

    def test_register_invalid_input(self):
        for args in (
            {"username": "al", "password": "secret123"},  # username too short
            {"username": "bad name", "password": "secret123"},  # space not allowed
            {"username": "alice", "password": "short"},  # password too short
            {},  # nothing given
        ):
            with self.subTest(args=args):
                self.assertEqual(self.request("register", args)["status"], "error")

    def test_users_persist_across_restarts(self):
        self.register()
        reloaded = UserStore(self.users_path, iterations=1_000)
        self.assertTrue(reloaded.verify_password("alice", "secret123"))

    @unittest.skipIf(os.name == "nt", "Windows uses ACLs; the mode only sets the read-only flag")
    def test_users_file_is_owner_only(self):
        self.register()
        mode = stat.S_IMODE(os.stat(self.users_path).st_mode)
        self.assertEqual(mode, USERS_FILE_MODE)

    def test_commands_require_login(self):
        for command in ("uptime", "info", "stop", "logout"):
            with self.subTest(command=command):
                response = self.request(command)
                self.assertEqual(response["status"], "error")
                self.assertIn("Login required", response["message"])
        self.assertTrue(self.thread.is_alive())  # stop was rejected

    def test_login(self):
        self.register()
        response = self.login()
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["data"]["username"], "alice")
        self.assertEqual(self.request("uptime")["status"], "ok")

    def test_login_wrong_password_and_unknown_user_look_the_same(self):
        self.register()
        wrong_password = self.login("alice", "wrong-pass")
        unknown_user = self.login("nobody", "secret123")
        self.assertEqual(wrong_password["status"], "error")
        self.assertEqual(wrong_password["message"], unknown_user["message"])
        self.assertEqual(self.request("uptime")["status"], "error")

    def test_login_invalid_args(self):
        for args in ({}, {"username": ["alice"], "password": "secret123"}):
            with self.subTest(args=args):
                self.assertEqual(self.request("login", args)["status"], "error")

    def test_login_twice(self):
        self.login_as()
        response = self.login()
        self.assertEqual(response["status"], "error")
        self.assertIn("Already logged in", response["message"])

    def test_logout(self):
        self.login_as()
        self.assertEqual(self.request("logout")["status"], "ok")
        self.assertIn("Login required", self.request("uptime")["message"])
        self.assertEqual(set(self.request("help")["data"]), {"register", "login", "help"})

    def test_new_connection_starts_logged_out(self):
        self.login_as()
        self.disconnect()
        self.connect()  # the server takes the next client after the first disconnects
        self.assertIn("Login required", self.request("uptime")["message"])

    def fail_logins(self, username="alice", times=3):
        for _ in range(times):
            self.assertIn("Invalid", self.login(username, "wrong-pass")["message"])

    def test_login_locked_out_after_repeated_failures(self):
        self.register()
        self.fail_logins()
        response = self.login()  # correct password, but locked out
        self.assertEqual(response["status"], "error")
        self.assertIn("Too many failed logins", response["message"])
        self.assertIn("Login required", self.request("uptime")["message"])

    def test_lockout_survives_reconnect(self):
        self.register()
        self.fail_logins()
        self.disconnect()
        self.connect()
        self.assertIn("Too many failed logins", self.login()["message"])

    def test_lockout_is_per_username(self):
        self.register()
        self.register("bob")
        self.fail_logins("alice")
        self.assertEqual(self.login("bob")["status"], "ok")

    def test_lockout_expires(self):
        self.register()
        self.fail_logins()
        self.now += 59
        self.assertIn("try again in 2 s", self.login()["message"])
        self.now += 1
        self.assertEqual(self.login()["status"], "ok")

    def test_successful_login_resets_failures(self):
        self.register()
        self.fail_logins(times=2)
        self.login()
        self.request("logout")
        self.fail_logins(times=2)
        self.assertEqual(self.login()["status"], "ok")

    def test_unknown_username_is_locked_out_like_existing_one(self):
        self.register()
        self.fail_logins("alice")
        self.fail_logins("nobody")
        self.assertEqual(self.login("alice")["message"], self.login("nobody")["message"])


if __name__ == "__main__":
    unittest.main()
