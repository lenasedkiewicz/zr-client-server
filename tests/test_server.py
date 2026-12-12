"""Tests for the server: version format, request handling (no sockets) and end-to-end."""

import contextlib
import errno
import io
import json
import os
import re
import socket
import ssl
import stat
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import client
import server as server_module  # "server" is taken: tests use it for Server instances
from client import make_client_context
from config import (
    ENCODING,
    HOST,
    MAX_MESSAGE_SIZE,
    MAX_PRIVATE_MESSAGE_CHARS,
    MAX_UNREAD_MESSAGES,
    PORT,
    ROLE_ADMIN,
    ROLE_USER,
    SERVER_CREATED,
    SERVER_VERSION,
    USERS_FILE_MODE,
)
from messages import MessageStore, MessagesFileError
from protocol import ConnectionClosed, MessageTooLong, receive_message, send_message
from server import Server, make_server_context
from throttle import LoginThrottle
from users import StorageError, UserStore, UsersFileError

# Test-only certificates (see tests/certs/README.md) - never used outside the tests.
CERTS_DIR = os.path.join(os.path.dirname(__file__), "certs")
TEST_CERT = os.path.join(CERTS_DIR, "test-server.crt")
TEST_KEY = os.path.join(CERTS_DIR, "test-server.key")
OTHER_CERT = os.path.join(CERTS_DIR, "other.crt")

# Official SemVer 2.0.0 regex, see https://semver.org/ (FAQ: "suggested regular expression").
# Kept verbatim so it can be compared with the spec. Python adds two traps the spec's regex
# doesn't expect: in a str pattern \d matches every Unicode digit (re.ASCII limits it to
# 0-9), and $ also matches before a final newline (fullmatch in is_semver rejects it).
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$",
    re.ASCII,
)


def is_semver(version: str) -> bool:
    """Return True if ``version`` is a SemVer 2.0.0 version string."""
    return SEMVER.fullmatch(version) is not None


class VersionTest(unittest.TestCase):
    def test_version_is_semver(self):
        self.assertTrue(is_semver(SERVER_VERSION), SERVER_VERSION)

    def test_semver_accepts_valid_versions(self):
        for version in ("0.1.0", "0.1.0-alpha", "1.0.0-rc.1", "1.2.3+build.7", "10.20.30"):
            with self.subTest(version=version):
                self.assertTrue(is_semver(version))

    def test_semver_rejects_invalid_versions(self):
        invalid = {
            "arabic-indic digits": "1\u0662.0.0",  # U+0662 ARABIC-INDIC DIGIT TWO
            "trailing newline": "0.1.0-alpha\n",
            "leading v": "v0.1.0",
            "leading zero": "01.0.0",
            "missing patch": "1.0",
        }
        for reason, version in invalid.items():
            with self.subTest(reason):
                self.assertFalse(is_semver(version))


class HandleRequestTest(unittest.TestCase):
    """Call ``Server.handle_request`` directly: no thread, no TLS, no client connection."""

    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        users = UserStore(os.path.join(tmp_dir.name, "users.json"), iterations=1_000)
        messages = MessageStore(os.path.join(tmp_dir.name, "messages.json"))
        self.server = Server(port=0, users=users, messages=messages,
                             tls_context=make_server_context(TEST_CERT, TEST_KEY))
        # The constructor binds a socket even though nothing listens or connects here.
        self.addCleanup(self.server.close)

    def handle(self, request, user="alice"):
        return self.server.handle_request(request, {"user": user})

    def test_request_must_be_an_object_with_a_string_command(self):
        for request in (
            ["info"],  # not an object
            "info",
            None,
            42,
            {},  # missing command
            {"args": {}},
            {"command": 42},  # command not a string
            {"command": None},
            {"command": ["info"]},
        ):
            with self.subTest(request=request):
                response = self.handle(request)
                self.assertEqual(response["status"], "error")
                self.assertIn("command", response["message"])

    def test_args_must_be_object(self):
        for args in (["not", "an", "object"], "x", 1, None):
            with self.subTest(args=args):
                response = self.handle({"command": "info", "args": args})
                self.assertEqual(response, {"status": "error", "message": '"args" must be a JSON object'})

    def test_unknown_command(self):
        response = self.handle({"command": "foo"})
        self.assertEqual(response["status"], "error")
        self.assertIn("foo", response["message"])

    def test_command_name_is_trimmed_and_case_insensitive(self):
        self.assertEqual(self.handle({"command": "  INFO "})["command"], "info")

    def test_login_required(self):
        response = self.handle({"command": "info"}, user=None)
        self.assertEqual(response["status"], "error")
        self.assertEqual(response["command"], "info")
        self.assertIn("Login required", response["message"])

    def register(self, username="alice", password="secret123"):
        args = {"username": username, "password": password}
        return self.handle({"command": "register", "args": args}, user=None)

    def test_register_taken_name_gets_the_same_reply(self):
        first = self.register("alice", "secret123")
        taken = self.register("alice", "other-pass1")
        self.assertEqual(first["status"], "ok")
        self.assertEqual(taken, first)  # nothing in the reply tells the two apart
        # The existing account is untouched: its password still works, the new one doesn't.
        self.assertTrue(self.server.users.verify_password("alice", "secret123"))
        self.assertFalse(self.server.users.verify_password("alice", "other-pass1"))

    def break_saves(self):
        """Make every save of the users file fail, as a read-only folder or a full disk would.

        A directory where the temporary file goes makes the real ``os.open`` fail, on
        Windows and Linux alike, with no mock.
        """
        os.mkdir(self.server.users.path + ".tmp")

    def test_failed_save_gets_an_error_reply_and_changes_nothing(self):
        self.break_saves()
        with self.assertLogs("server", level="WARNING") as logs:
            response = self.register("alice", "secret123")
        self.assertEqual(response, {"status": "error", "command": "register", "message": "The server could not save the change. Nothing was changed; try again later"})
        # Memory still matches the file: the account that wasn't saved can't log in.
        self.assertNotIn("alice", self.server.users.users)
        self.assertFalse(self.server.users.verify_password("alice", "secret123"))
        self.assertIn("register", logs.output[0])
        self.assertNotIn("secret123", logs.output[0])  # the request is never logged

    def test_register_hashes_even_when_the_name_is_taken(self):
        # Equal work, so the response time doesn't tell the two cases apart either.
        # Counting calls instead of timing them keeps the test exact and fast.
        self.register("alice", "secret123")
        with mock.patch.object(UserStore, "_hash", wraps=UserStore._hash) as hashed:
            self.register("alice", "other-pass1")
        hashed.assert_called_once()

    def test_ok(self):
        response = self.handle({"command": "info"})
        self.assertEqual(response, {
            "status": "ok",
            "command": "info",
            "data": {"version": SERVER_VERSION, "created": SERVER_CREATED},
        })

    def test_uptime_is_the_difference_between_clock_readings(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        users = UserStore(os.path.join(tmp_dir.name, "users.json"), iterations=1_000)
        messages = MessageStore(os.path.join(tmp_dir.name, "messages.json"))
        now = [100.0]  # fake clock: the test moves it, nothing sleeps
        server = Server(port=0, users=users, messages=messages,
                        tls_context=make_server_context(TEST_CERT, TEST_KEY), clock=lambda: now[0])
        self.addCleanup(server.close)
        now[0] = 3725.5
        response = server.handle_request({"command": "uptime"}, {"user": "alice"})
        self.assertEqual(response["data"], {"uptime_seconds": 3625.5, "uptime": "1:00:25"})

    def test_handler_value_error_becomes_error_reply(self):
        response = self.handle({"command": "login", "args": {"username": 42}}, user=None)
        self.assertEqual(response, {
            "status": "error", "command": "login", "message": "Invalid username or password",
        })

    # Half of a UTF-16 pair: a valid Python string and valid JSON, but UTF-8 can't encode it.
    LONE_SURROGATE = "secret12\ud800"

    def test_register_with_an_unencodable_password(self):
        # UnicodeEncodeError is a ValueError, so without a check its text becomes the reply.
        self.register("alice", "secret123")
        for username in ("alice", "bob"):  # taken and free: the same reply
            with self.subTest(username):
                self.assertEqual(self.register(username, self.LONE_SURROGATE), {
                    "status": "error", "command": "register",
                    "message": "Password contains a character that can't be used",
                })
        self.assertNotIn("bob", self.server.users.users)

    def test_login_with_an_unencodable_password_is_a_failed_login(self):
        self.add_user("alice")
        for username in ("alice", "nobody"):
            with self.subTest(username):
                args = {"username": username, "password": self.LONE_SURROGATE}
                with mock.patch.object(UserStore, "_hash", wraps=UserStore._hash) as hashed:
                    response = self.handle({"command": "login", "args": args}, user=None)
                self.assertEqual(response, {
                    "status": "error", "command": "login",
                    "message": "Invalid username or password",
                })
                hashed.assert_called_once()  # equal work, so the time doesn't tell them apart
                self.assertEqual(self.server.login_throttle.failures[username], 1)

    def test_password_outside_ascii_works(self):
        # The check refuses only what UTF-8 can't encode: Polish letters and emoji are fine.
        password = "zażółć \U0001f600"
        self.assertEqual(self.register("alice", password)["status"], "ok")
        args = {"username": "alice", "password": password}
        response = self.handle({"command": "login", "args": args}, user=None)
        self.assertEqual(response["status"], "ok")

    def add_user(self, username, role=ROLE_USER):
        self.server.users.create_user(username, "secret123", role=role)

    def test_stop_clears_running(self):
        self.add_user("root", ROLE_ADMIN)
        self.server.running = True
        response = self.handle({"command": "stop"}, user="root")
        self.assertEqual(response["status"], "ok")
        self.assertFalse(self.server.running)

    def test_stop_requires_login(self):
        self.server.running = True
        response = self.handle({"command": "stop"}, user=None)
        self.assertEqual(response["status"], "error")
        self.assertIn("Login required", response["message"])  # not "Admin only"
        self.assertTrue(self.server.running)

    def test_stop_is_admin_only(self):
        self.add_user("alice")
        self.server.running = True
        response = self.handle({"command": "stop"}, user="alice")
        self.assertEqual(response, {"status": "error", "command": "stop", "message": "Admin only"})
        self.assertTrue(self.server.running)
        self.assertEqual(self.handle({"command": "info"}, user="alice")["status"], "ok")

    def test_role_is_read_on_every_request(self):
        # A role changed in the store counts on the next request, without logging in again.
        self.add_user("alice")
        self.server.running = True
        self.assertEqual(self.handle({"command": "stop"}, user="alice")["status"], "error")
        self.server.users.promote("alice")
        self.assertEqual(self.handle({"command": "stop"}, user="alice")["status"], "ok")
        self.server.users.users["alice"]["role"] = ROLE_USER
        self.assertEqual(self.handle({"command": "stop"}, user="alice")["status"], "error")

    def test_account_missing_from_the_store_is_not_an_admin(self):
        self.assertEqual(self.handle({"command": "stop"}, user="ghost")["message"], "Admin only")

    def test_unknown_access_level_denies(self):
        # Deny by default: a typo in a level must lock the command, even for an admin.
        self.add_user("root", ROLE_ADMIN)
        handler, description, _ = self.server.commands["info"]
        self.server.commands["info"] = (handler, description, "Admin")  # not "admin"
        response = self.handle({"command": "info"}, user="root")
        self.assertEqual(response, {"status": "error", "command": "info", "message": "Permission denied"})
        self.assertNotIn("info", self.handle({"command": "help"}, user="root")["data"])

    def test_unknown_role_is_not_an_admin(self):
        for role in ("Admin", "superadmin", None, ["admin"]):
            with self.subTest(role=role):
                self.server.users.users["odd"] = {"role": role}
                self.assertEqual(self.handle({"command": "stop"}, user="odd")["message"], "Admin only")

    def test_users_lists_accounts_for_an_admin(self):
        self.add_user("root", ROLE_ADMIN)
        self.server.users.users["root"]["protected"] = True
        self.add_user("alice")
        self.add_user("boss", ROLE_ADMIN)
        response = self.handle({"command": "users"}, user="root")
        self.assertEqual(response, {"status": "ok", "command": "users", "data": {
            "total": 3,
            "users": [  # file order: the order the accounts were created
                {"username": "root", "role": ROLE_ADMIN, "protected": True},
                {"username": "alice", "role": ROLE_USER, "protected": False},
                {"username": "boss", "role": ROLE_ADMIN, "protected": False},
            ],
        }})

    def test_users_never_shows_secrets(self):
        # An allowlist: exactly these keys, so a field added to the record later can't leak.
        self.add_user("root", ROLE_ADMIN)
        self.add_user("alice")
        for entry in self.handle({"command": "users"}, user="root")["data"]["users"]:
            with self.subTest(entry=entry["username"]):
                self.assertEqual(set(entry), {"username", "role", "protected"})

    def test_users_is_admin_only(self):
        self.add_user("alice")
        response = self.handle({"command": "users"}, user="alice")
        self.assertEqual(response, {"status": "error", "command": "users", "message": "Admin only"})
        self.assertEqual(self.handle({"command": "info"}, user="alice")["status"], "ok")
        self.assertIn("Login required", self.handle({"command": "users"}, user=None)["message"])

    def test_users_list_is_capped_but_total_counts_all(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("alice")
        self.add_user("bob")
        with mock.patch.object(server_module, "MAX_LISTED_USERS", 2):
            data = self.handle({"command": "users"}, user="root")["data"]
        self.assertEqual(data["total"], 3)
        self.assertEqual([entry["username"] for entry in data["users"]], ["root", "alice"])

    def test_a_full_users_reply_fits_in_one_message(self):
        # Guard for MAX_LISTED_USERS: the longest possible reply must stay under the client's
        # MAX_MESSAGE_SIZE, or listing users would end the admin's own session.
        records = self.server.users.users
        for number in range(server_module.MAX_LISTED_USERS):
            records[f"{number:03d}".ljust(32, "x")] = {"role": ROLE_ADMIN, "protected": True}
        records["root"] = {"role": ROLE_ADMIN}
        response = self.handle({"command": "users"}, user="root")
        self.assertEqual(len(response["data"]["users"]), server_module.MAX_LISTED_USERS)
        self.assertLess(len(json.dumps(response).encode(ENCODING)), MAX_MESSAGE_SIZE)

    def promote(self, username, by="root"):
        return self.handle({"command": "promote", "args": {"username": username}}, user=by)

    def test_admin_promotes_a_user(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.assertEqual(self.handle({"command": "users"}, user="bob")["message"], "Admin only")
        self.assertEqual(self.promote("bob"), {
            "status": "ok", "command": "promote", "data": {"message": "bob is now an admin"},
        })
        # The very next request: no new login, no restart.
        self.assertEqual(self.handle({"command": "users"}, user="bob")["status"], "ok")

    def test_promote_is_admin_only(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        refused = self.promote("bob", by="bob")  # yourself: the obvious attack
        self.assertEqual(refused, {"status": "error", "command": "promote", "message": "Admin only"})
        self.assertIn("Login required", self.promote("bob", by=None)["message"])
        self.assertEqual(self.server.users.role_of("bob"), ROLE_USER)

    def test_promote_refuses_a_bad_target(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        before = json.dumps(self.server.users.users)
        for target, message in (
            ("nobody", "No such user"),
            ("BOB", "No such user"),  # usernames are case-sensitive
            (None, "No such user"),
            (["bob"], "No such user"),  # not hashable: a dict lookup would raise TypeError
            ({"bob": 1}, "No such user"),
            ("root", "root is already an admin"),
        ):
            with self.subTest(target=target):
                self.assertEqual(self.promote(target), {
                    "status": "error", "command": "promote", "message": message,
                })
        no_args = self.handle({"command": "promote"}, user="root")
        self.assertEqual(no_args["message"], "No such user")
        self.assertEqual(json.dumps(self.server.users.users), before)

    def test_failed_save_leaves_the_user_unpromoted(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.break_saves()
        with self.assertLogs("server", level="WARNING"):
            response = self.promote("bob")
        self.assertIn("could not save", response["message"])
        self.assertEqual(self.handle({"command": "users"}, user="bob")["message"], "Admin only")

    def add_superadmin(self, username="root"):
        self.server.users.create_user(username, "secret123", role=ROLE_ADMIN, protected=True)

    def demote(self, username, by="root"):
        return self.handle({"command": "demote", "args": {"username": username}}, user=by)

    def test_superadmin_demotes_an_admin(self):
        self.add_superadmin()
        self.add_user("boss", ROLE_ADMIN)
        self.server.running = True
        self.assertEqual(self.demote("boss"), {
            "status": "ok", "command": "demote", "data": {"message": "boss is now a regular user"},
        })
        # The very next request: an open session loses the role at once.
        self.assertEqual(self.handle({"command": "stop"}, user="boss")["message"], "Admin only")
        self.assertTrue(self.server.running)
        self.assertEqual(self.handle({"command": "info"}, user="boss")["status"], "ok")

    def test_demote_is_superadmin_only(self):
        self.add_superadmin()
        self.add_user("boss", ROLE_ADMIN)
        self.add_user("chief", ROLE_ADMIN)
        self.add_user("alice")
        for by, target in (
            ("boss", "chief"),  # admins can't demote each other
            ("boss", "boss"),  # nor themselves
            ("boss", "root"),
            ("alice", "boss"),
            ("ghost", "boss"),  # an account missing from the store
        ):
            with self.subTest(by=by, target=target):
                self.assertEqual(self.demote(target, by=by), {
                    "status": "error", "command": "demote", "message": "Superadmin only",
                })
        self.assertIn("Login required", self.demote("boss", by=None)["message"])
        # A stray flag on a regular admin is not "true", so it grants nothing.
        self.server.users.users["boss"]["protected"] = "true"
        self.assertEqual(self.demote("chief", by="boss")["message"], "Superadmin only")
        for name in ("root", "boss", "chief"):
            self.assertEqual(self.server.users.role_of(name), ROLE_ADMIN)

    def test_demote_refuses_a_bad_target(self):
        self.add_superadmin()
        self.add_user("bob")
        before = json.dumps(self.server.users.users)
        for target, message in (
            ("nobody", "No such user"),
            ("ROOT", "No such user"),  # usernames are case-sensitive
            (None, "No such user"),
            (["bob"], "No such user"),
            ({"bob": 1}, "No such user"),
            ("bob", "bob is not an admin"),
            ("root", "The superadmin can't be demoted"),  # even by themselves
        ):
            with self.subTest(target=target):
                self.assertEqual(self.demote(target), {
                    "status": "error", "command": "demote", "message": message,
                })
        no_args = self.handle({"command": "demote"}, user="root")
        self.assertEqual(no_args["message"], "No such user")
        self.assertEqual(json.dumps(self.server.users.users), before)

    def test_failed_save_leaves_the_admin_in_place(self):
        self.add_superadmin()
        self.add_user("boss", ROLE_ADMIN)
        self.break_saves()
        with self.assertLogs("server", level="WARNING"):
            response = self.demote("boss")
        self.assertIn("could not save", response["message"])
        self.assertEqual(self.handle({"command": "users"}, user="boss")["status"], "ok")

    def remove(self, username, by="root"):
        return self.handle({"command": "remove", "args": {"username": username}}, user=by)

    def login_reply(self, username, password="secret123"):
        args = {"username": username, "password": password}
        return self.handle({"command": "login", "args": args}, user=None)

    def test_admin_removes_a_user(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.assertEqual(self.remove("bob"), {
            "status": "ok", "command": "remove", "data": {"message": "bob has been removed"},
        })
        self.assertEqual(self.login_reply("bob")["message"], "Invalid username or password")
        with open(self.server.users.path, encoding=ENCODING) as f:
            self.assertEqual(list(json.load(f)), ["root"])

    def test_remove_takes_the_messages_with_the_account(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.add_user("alice")
        sent = {"from": "bob", "sent": "2026-12-01T10:15:00", "text": "Hi!"}
        self.server.messages.inboxes.update({
            "bob": {"next_number": 1, "unread": [dict(sent, **{"from": "alice"})], "read": []},
            "alice": {"next_number": 1, "unread": [sent], "read": []},
        })
        self.assertEqual(self.remove("bob")["status"], "ok")
        reloaded = MessageStore(self.server.messages.path)
        self.assertNotIn("bob", reloaded.inboxes)
        self.assertIs(reloaded.inboxes["alice"]["unread"][0]["sender_removed"], True)

    def test_remove_with_a_failed_messages_save_still_removes(self):
        # The account is gone either way, so the reply is ok and says what is left on disk.
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.server.messages.inboxes["bob"] = {"next_number": 1, "unread": [], "read": []}
        os.mkdir(self.server.messages.path + ".tmp")  # every save of messages.json fails
        with self.assertLogs("server", level="WARNING") as logs:
            response = self.remove("bob")
        self.assertEqual(response["status"], "ok")
        self.assertIn("could not be deleted from disk yet", response["data"]["message"])
        self.assertNotIn("bob", self.server.users.users)
        self.assertNotIn("bob", self.server.messages.inboxes)  # gone from memory at once
        self.assertIn("messages.json", logs.output[0])
        self.assertEqual(self.handle({"command": "help"}, user="root")["status"], "ok")

    def test_remove_is_admin_only(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("alice")
        self.add_user("bob")
        refused = self.remove("bob", by="alice")
        self.assertEqual(refused, {"status": "error", "command": "remove", "message": "Admin only"})
        self.assertIn("Login required", self.remove("bob", by=None)["message"])
        self.assertIn("bob", self.server.users.users)

    def test_remove_refuses_a_bad_target(self):
        self.add_superadmin()
        self.add_user("boss", ROLE_ADMIN)
        self.add_user("bob")
        before = json.dumps(self.server.users.users)
        for by, target, message in (
            ("root", "nobody", "No such user"),
            ("root", "BOB", "No such user"),  # usernames are case-sensitive
            ("root", None, "No such user"),
            ("root", ["bob"], "No such user"),
            ("root", {"bob": 1}, "No such user"),
            ("root", "boss", "Admins can't be removed"),
            ("root", "root", "Admins can't be removed"),  # the superadmin, even by itself
            ("boss", "boss", "Admins can't be removed"),  # nor any admin by themselves
            ("boss", "root", "Admins can't be removed"),
        ):
            with self.subTest(by=by, target=target):
                self.assertEqual(self.remove(target, by=by), {
                    "status": "error", "command": "remove", "message": message,
                })
        no_args = self.handle({"command": "remove"}, user="root")
        self.assertEqual(no_args["message"], "No such user")
        self.assertEqual(json.dumps(self.server.users.users), before)

    def test_removed_name_is_registered_again_without_a_lockout(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        throttle = self.server.login_throttle
        for _ in range(throttle.max_failures):
            self.login_reply("bob", "wrong-pass1")
        self.assertIn("Too many failed logins", self.login_reply("bob")["message"])
        self.remove("bob")
        self.register("bob", "new-pass123")  # someone else now
        self.assertEqual(self.login_reply("bob", "new-pass123")["status"], "ok")

    def test_failed_save_leaves_the_user_and_the_lockout(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.login_reply("bob", "wrong-pass1")
        self.break_saves()
        with self.assertLogs("server", level="WARNING"):
            response = self.remove("bob")
        self.assertIn("could not save", response["message"])
        self.assertIn("bob", self.server.users.users)
        self.assertEqual(self.server.login_throttle.failures["bob"], 1)

    def send(self, username, text, by="alice"):
        args = {"username": username, "text": text}
        return self.handle({"command": "send", "args": args}, user=by)

    def unread(self, username):
        inbox = MessageStore(self.server.messages.path).inboxes.get(username)
        return [(m["from"], m["text"]) for m in inbox["unread"]] if inbox else []

    def test_send_stores_the_message_for_the_recipient(self):
        self.add_user("alice")
        self.add_user("bob")
        self.assertEqual(self.send("bob", "Cześć!"), {
            "status": "ok", "command": "send", "data": {"message": "Message sent to bob"},
        })
        self.assertEqual(self.send("alice", "note to self")["status"], "ok")
        self.assertEqual(self.unread("bob"), [("alice", "Cześć!")])
        self.assertEqual(self.unread("alice"), [("alice", "note to self")])

    def test_send_takes_the_sender_from_the_session(self):
        # A "from" in the request must not let anyone write as somebody else.
        self.add_user("alice")
        self.add_user("bob")
        args = {"username": "bob", "text": "hi", "from": "root"}
        self.handle({"command": "send", "args": args}, user="alice")
        self.assertEqual(self.unread("bob"), [("alice", "hi")])

    def test_send_needs_a_login(self):
        self.add_user("bob")
        self.assertIn("Login required", self.send("bob", "hi", by=None)["message"])
        self.assertEqual(self.unread("bob"), [])

    def test_full_inbox_and_unknown_user_get_the_same_reply(self):
        self.add_user("alice")
        self.add_user("bob")
        for _ in range(MAX_UNREAD_MESSAGES):
            self.assertEqual(self.send("bob", "hi")["status"], "ok")
        full = self.send("bob", "one too many")
        self.assertEqual(full, {
            "status": "error", "command": "send",
            "message": "Inbox is full or user does not exist",
        })
        for unknown in ("nobody", "BOB", "", None, 42, ["bob"], {"bob": 1}):
            with self.subTest(unknown=unknown):
                self.assertEqual(self.send(unknown, "hi"), full)
        self.assertEqual(len(self.unread("bob")), MAX_UNREAD_MESSAGES)
        self.assertEqual(list(self.server.messages.inboxes), ["bob"])  # none for unknown names

    def test_send_to_an_account_without_a_role_works(self):
        # A record from before roles existed is a regular user, so it can get messages.
        self.add_user("alice")
        self.add_user("bob")
        del self.server.users.users["bob"]["role"]
        self.assertEqual(self.send("bob", "hi")["status"], "ok")

    def test_bad_text_gets_the_same_error_for_any_recipient(self):
        # Checked before the recipient, so the reply can't tell whether the name exists.
        self.add_user("alice")
        self.add_user("bob")
        for text in (None, ["hi"], "", "x" * (MAX_PRIVATE_MESSAGE_CHARS + 1), "\x1b[2J", "a\nb"):
            with self.subTest(text=ascii(text)[:20]):
                response = self.send("bob", text)
                self.assertEqual(response["status"], "error")
                self.assertIn("Message", response["message"])
                self.assertEqual(self.send("nobody", text), response)
        self.assertEqual(self.unread("bob"), [])

    def test_failed_send_is_not_stored_and_the_server_goes_on(self):
        self.add_user("alice")
        self.add_user("bob")
        os.mkdir(self.server.messages.path + ".tmp")  # every save of messages.json fails
        with self.assertLogs("server", level="WARNING") as logs:
            response = self.send("bob", "a private text")
        self.assertIn("could not save", response["message"])
        self.assertNotIn("private", logs.output[0])  # the text is never logged
        self.assertEqual(self.server.messages.inboxes, {})
        self.assertEqual(self.handle({"command": "info"})["status"], "ok")

    def test_inbox_shows_only_the_callers_messages(self):
        self.add_user("alice")
        self.add_user("bob")
        self.add_superadmin()
        self.server.messages.inboxes["bob"] = {"next_number": 2, "unread": [], "read": [
            {"from": "alice", "sent": "2026-12-01T10:15:00", "text": "for bob", "number": 1},
        ]}
        self.send("bob", "also for bob")
        empty = {"status": "ok", "command": "inbox", "data": {"unread": 0, "read": []}}
        # A name in args is ignored, so nobody can ask for another inbox, not even an admin.
        for user in ("alice", "root"):
            for args in ({}, {"username": "bob"}):
                with self.subTest(user=user, args=args):
                    request = {"command": "inbox", "args": args}
                    self.assertEqual(self.handle(request, user=user), empty)
        self.assertEqual(self.handle({"command": "inbox"}, user="bob")["data"], {
            "unread": 1,
            "read": [{"number": 1, "from": "alice", "sent": "2026-12-01T10:15:00",
                      "preview": "for bob"}],
        })

    def test_inbox_needs_a_login(self):
        response = self.handle({"command": "inbox"}, user=None)
        self.assertIn("Login required", response["message"])

    def test_help_lists_only_what_the_caller_may_run(self):
        self.add_user("alice")
        self.add_user("boss", ROLE_ADMIN)
        self.add_superadmin()
        everyone = {"register", "login", "help"}
        users = everyone | {"logout", "uptime", "info", "send", "inbox"}
        admins = users | {"stop", "users", "promote", "remove"}
        superadmin = admins | {"demote"}
        for user, expected in (
            (None, everyone), ("alice", users), ("boss", admins), ("root", superadmin),
        ):
            with self.subTest(user=user):
                self.assertEqual(set(self.handle({"command": "help"}, user=user)["data"]), expected)


class ServerCloseTest(unittest.TestCase):
    """The server releases its listening socket on every path, including failed start-up.

    These tests check that the socket is closed (``fileno() == -1``) rather than binding the
    port again: a failed rebind could also mean the port is in TIME_WAIT or taken by another
    process, so ``fileno()`` is the direct check.
    """

    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.users = UserStore(os.path.join(tmp_dir.name, "users.json"), iterations=1_000)
        self.messages = MessageStore(os.path.join(tmp_dir.name, "messages.json"))

    def make_server(self):
        server = Server(port=0, users=self.users, messages=self.messages,
                        tls_context=make_server_context(TEST_CERT, TEST_KEY))
        self.addCleanup(server.close)  # safe even if the test closed it already
        return server

    def assert_closed(self, sock):
        self.assertEqual(sock.fileno(), -1, "listening socket is still open")

    def test_close_closes_the_listening_socket(self):
        server = self.make_server()
        server.close()
        self.assert_closed(server.sock)

    def test_close_twice_is_safe(self):
        server = self.make_server()
        server.close()
        server.close()  # must not raise
        self.assert_closed(server.sock)

    def test_with_block_closes_the_socket_even_on_error(self):
        server = self.make_server()
        with self.assertRaises(RuntimeError):  # __exit__ must not swallow the exception
            with server as entered:
                self.assertIs(entered, server)
                raise RuntimeError("boom")
        self.assert_closed(server.sock)

    def test_failed_listen_closes_the_socket(self):
        server = self.make_server()
        # Patched on the class: socket.socket uses __slots__, so an instance can't be patched.
        with mock.patch.object(socket.socket, "listen", side_effect=OSError("listen failed")):
            with self.assertRaises(OSError):
                server.serve_forever()
        self.assert_closed(server.sock)
        self.assertFalse(server.listening.is_set())

    def test_failed_bind_closes_the_socket(self):
        # The constructor raises, so the test never gets the server: record which socket
        # close() ran on, and let the real close() run too.
        real_close = socket.socket.close
        with mock.patch.object(socket.socket, "bind", side_effect=OSError("bind failed")), \
                mock.patch.object(socket.socket, "close", autospec=True, side_effect=real_close) as close:
            with self.assertRaises(OSError):
                Server(port=0, users=self.users, messages=self.messages,
                       tls_context=make_server_context(TEST_CERT, TEST_KEY))
        close.assert_called_once()
        self.assert_closed(close.call_args.args[0])


class PortExclusivityTest(unittest.TestCase):
    """A second server can't take the port of one that is listening, on any OS."""

    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.users = UserStore(os.path.join(tmp_dir.name, "users.json"), iterations=1_000)
        self.messages = MessageStore(os.path.join(tmp_dir.name, "messages.json"))

    def make_server(self, port=0):
        server = Server(port=port, users=self.users, messages=self.messages,
                        tls_context=make_server_context(TEST_CERT, TEST_KEY))
        self.addCleanup(server.close)
        return server

    def test_second_server_on_a_listening_port_is_refused(self):
        first = self.make_server()
        thread = threading.Thread(target=first.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, timeout=5)
        # Registered after join, so it runs first: the accept loop exits within a second.
        self.addCleanup(setattr, first, "running", False)
        # Listening, not just bound: Linux lets two SO_REUSEADDR sockets share a port until
        # one of them listens.
        self.assertTrue(first.listening.wait(timeout=5), "server did not start listening")
        with self.assertRaises(OSError):
            self.make_server(port=first.address[1])

    @unittest.skipUnless(hasattr(socket, "SO_EXCLUSIVEADDRUSE"), "Windows-only socket option")
    def test_windows_socket_is_exclusive(self):
        server = self.make_server()
        self.assertTrue(server.sock.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE))
        self.assertFalse(server.sock.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR))


class ServerMainTest(unittest.TestCase):
    """``server.main()`` turns a failed start-up into one message and exit code 1."""

    def run_main(self, make_context=None, admin_error=None, users_error=None,
                 messages_error=None, message_store=None):
        """Call ``main()``; return the printed text. A traceback would fail the test with it.

        ``make_context`` stands in for ``make_server_context``. By default it returns the test
        certificate's context, because ``server.crt`` is not in CI. ``admin_error``,
        ``users_error`` and ``messages_error``, if given, are raised by the stand-ins for
        ``ensure_admin``, ``UserStore`` and ``MessageStore``. ``message_store`` replaces the
        ``MessageStore`` stand-in, whose default has nothing to clean up.
        """
        if make_context is None:
            make_context = mock.Mock(return_value=make_server_context(TEST_CERT, TEST_KEY))
        if message_store is None:
            message_store = mock.Mock(side_effect=messages_error)
            message_store.return_value.drop_orphans.return_value = []
        output = io.StringIO()
        # main() would read the real users.json and messages.json and ask for an admin; none
        # of that is under test.
        with mock.patch("server.UserStore", side_effect=users_error), \
                mock.patch("server.MessageStore", message_store), \
                mock.patch("server.ensure_admin", side_effect=admin_error), \
                mock.patch("server.make_server_context", make_context), \
                contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as raised:
                server_module.main()
        self.assertEqual(raised.exception.code, 1)
        return output.getvalue()

    def test_users_file_that_cant_be_saved_gives_a_message(self):
        error = StorageError("Could not save users.json: [Errno 13] Permission denied")
        output = self.run_main(admin_error=error)
        self.assertIn("Could not save users.json: [Errno 13] Permission denied", output)
        self.assertIn("Check that the server may write users.json", output)

    def test_broken_users_file_gives_a_message(self):
        error = UsersFileError("users.json: account 'bob' is not a valid record")
        output = self.run_main(users_error=error)
        self.assertIn("account 'bob' is not a valid record", output)
        self.assertIn("Fix or restore users.json", output)

    def test_broken_messages_file_gives_a_message(self):
        error = MessagesFileError("messages.json: inbox 'alice' is not a valid inbox")
        with mock.patch("server.Server") as server_class:
            output = self.run_main(messages_error=error)
        self.assertIn("inbox 'alice' is not a valid inbox", output)
        self.assertIn("Fix or restore messages.json", output)
        server_class.assert_not_called()  # refused before the port is bound

    def test_messages_clean_up_that_cant_be_saved_gives_a_message(self):
        error = StorageError("Could not save messages.json: [Errno 13] Permission denied")
        store_class = mock.Mock()
        store_class.return_value.drop_orphans.side_effect = error
        with mock.patch("server.Server") as server_class:
            output = self.run_main(message_store=store_class)
        self.assertIn("Could not save messages.json", output)
        self.assertIn("Check that the server may write messages.json", output)
        server_class.return_value.serve_forever.assert_not_called()

    def test_messages_clean_up_is_reported(self):
        store_class = mock.Mock()
        store_class.return_value.drop_orphans.return_value = ["bob"]
        with mock.patch("server.Server") as server_class:
            # Ends main() where the real server would start serving.
            server_class.return_value.serve_forever.side_effect = SystemExit(1)
            output = self.run_main(message_store=store_class)
        self.assertIn("dropped what was kept for accounts that no longer exist: bob", output)

    def test_taken_port_gives_a_message(self):
        # A real conflict, not a mock: another program listens on the port first.
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(holder.close)
        holder.bind((HOST, 0))
        holder.listen()
        port = holder.getsockname()[1]
        with mock.patch("server.PORT", port):
            output = self.run_main()
        self.assertIn(f"Could not listen on {HOST}:{port}: the port is already in use.", output)
        self.assertIn("change PORT in config.py", output)

    def test_other_bind_error_gives_a_message(self):
        # e.g. WinError 10013: a port Windows reserves (Hyper-V), or a HOST this machine lacks.
        error = OSError(errno.EACCES, "Permission denied")
        with mock.patch("server.Server", side_effect=error):
            output = self.run_main()
        self.assertIn(f"Could not listen on {HOST}:{PORT} (", output)
        self.assertIn("Permission denied", output)

    def test_missing_certificate_still_gives_the_openssl_hint(self):
        # FileNotFoundError is an OSError too: its own except clause must come first.
        missing = os.path.join(tempfile.gettempdir(), "no-such-dir", "server.crt")
        output = self.run_main(lambda: make_server_context(missing, missing))
        self.assertIn("TLS certificate or key not found", output)
        self.assertNotIn("Could not listen", output)

    def test_unusable_certificate_is_not_called_a_bind_error(self):
        # ssl.SSLError is an OSError too, so a shared except clause would say "Could not
        # listen". A real broken file, loaded by the real make_server_context.
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        broken = os.path.join(tmp_dir.name, "server.crt")
        with open(broken, "w", encoding="ascii") as f:
            f.write("not a certificate\n")
        output = self.run_main(lambda: make_server_context(broken, broken))
        self.assertIn("TLS certificate or key can't be used", output)
        self.assertIn("openssl req", output)  # how to create them again
        self.assertNotIn("Could not listen", output)

    def test_unreadable_certificate_is_not_called_a_bind_error(self):
        # No read permission, or server.crt is a directory (on Windows both give errno 13).
        # Mocked: what a directory raises differs between systems, this doesn't.
        error = PermissionError(errno.EACCES, "Permission denied", "server.crt")
        output = self.run_main(mock.Mock(side_effect=error))
        self.assertIn("TLS certificate or key can't be used", output)
        self.assertIn("Permission denied", output)
        self.assertIn("readable files", output)
        self.assertNotIn("Could not listen", output)


class DroppedClientLoggingTest(unittest.TestCase):
    """Call ``Server.handle_client`` with a fake connection: failures happen on demand."""

    ADDR = ("192.0.2.1", 5000)  # documentation-only address (RFC 5737)

    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        users = UserStore(os.path.join(tmp_dir.name, "users.json"), iterations=1_000)
        messages = MessageStore(os.path.join(tmp_dir.name, "messages.json"))
        self.server = Server(port=0, users=users, messages=messages,
                             tls_context=make_server_context(TEST_CERT, TEST_KEY))
        self.addCleanup(self.server.close)
        self.server.running = True  # handle_client loops only while the server runs

    def assert_drop_logged_as_warning(self):
        with self.assertLogs("server", level="WARNING") as logs:
            self.server.handle_client(mock.MagicMock(), self.ADDR)
        self.assertEqual(len(logs.records), 1)
        self.assertEqual(logs.records[0].levelname, "WARNING")
        self.assertIn("192.0.2.1:5000", logs.records[0].getMessage())

    def test_failed_read_is_logged(self):
        with mock.patch("server.receive_message", side_effect=ConnectionResetError("reset")):
            self.assert_drop_logged_as_warning()

    def test_failed_send_is_logged(self):
        with mock.patch("server.receive_message", return_value={"command": "help"}), \
                mock.patch("server.send_message", side_effect=ConnectionResetError("reset")):
            self.assert_drop_logged_as_warning()

    def test_unterminated_message_gets_a_best_effort_error_reply(self):
        with mock.patch("server.receive_message", side_effect=ConnectionClosed(discarded=19)), \
                mock.patch("server.send_message") as send:
            self.assert_drop_logged_as_warning()
        send.assert_called_once()
        response = send.call_args.args[1]
        self.assertEqual(response["status"], "error")
        self.assertIn("newline", response["message"])

    def test_unterminated_message_reply_to_a_gone_client_is_not_a_second_warning(self):
        # The client has hung up, so a failed reply is expected: one warning, no traceback.
        with mock.patch("server.receive_message", side_effect=ConnectionClosed(discarded=19)), \
                mock.patch("server.send_message", side_effect=BrokenPipeError("gone")):
            self.assert_drop_logged_as_warning()

    def test_oversized_message_gets_an_error_reply_and_ends_the_session(self):
        with mock.patch("server.receive_message", side_effect=MessageTooLong(16)) as receive, \
                mock.patch("server.send_message") as send:
            self.assert_drop_logged_as_warning()
        receive.assert_called_once()  # no second read: the tail of the line is never parsed
        send.assert_called_once()
        response = send.call_args.args[1]
        self.assertEqual(response["status"], "error")
        self.assertIn("too long", response["message"])

    def test_oversized_message_reply_to_a_gone_client_is_not_a_second_warning(self):
        with mock.patch("server.receive_message", side_effect=MessageTooLong(16)), \
                mock.patch("server.send_message", side_effect=BrokenPipeError("gone")):
            self.assert_drop_logged_as_warning()

    def test_idle_client_gets_an_error_reply_and_ends_the_session(self):
        with mock.patch("server.receive_message", side_effect=TimeoutError("timed out")) as receive, \
                mock.patch("server.send_message") as send:
            self.assert_drop_logged_as_warning()
        receive.assert_called_once()  # no second read from a stream that timed out
        send.assert_called_once()
        response = send.call_args.args[1]
        self.assertEqual(response["status"], "error")
        self.assertIn("Idle", response["message"])

    def test_idle_client_reply_to_a_gone_client_is_not_a_second_warning(self):
        with mock.patch("server.receive_message", side_effect=TimeoutError("timed out")), \
                mock.patch("server.send_message", side_effect=BrokenPipeError("gone")):
            self.assert_drop_logged_as_warning()

    def test_clean_close_is_not_logged_as_a_warning(self):
        with mock.patch("server.receive_message", side_effect=ConnectionClosed()), \
                mock.patch("server.send_message") as send, \
                self.assertNoLogs("server", level="WARNING"):
            self.server.handle_client(mock.MagicMock(), self.ADDR)
        send.assert_not_called()


class ServerTest(unittest.TestCase):
    """End-to-end: a real server thread, TLS and a client socket."""

    def setUp(self):
        # Each test gets its own users file; few iterations keep the tests fast.
        self.tmp_dir = tempfile.TemporaryDirectory()
        # Each cleanup is registered right after its resource exists; they run last-in-first-out
        # even if setUp fails halfway or another cleanup raises.
        self.addCleanup(self.tmp_dir.cleanup)
        self.users_path = os.path.join(self.tmp_dir.name, "users.json")
        users = UserStore(self.users_path, iterations=1_000)
        # Fake clock: tests move self.now forward instead of sleeping through a lockout.
        self.now = 0.0
        self.throttle = LoginThrottle(max_failures=3, lockout_seconds=60, clock=lambda: self.now)
        self.server = Server(  # port 0 = let the OS pick a free port
            port=0,
            users=users,
            messages=MessageStore(os.path.join(self.tmp_dir.name, "messages.json")),
            tls_context=make_server_context(TEST_CERT, TEST_KEY),
            login_throttle=self.throttle,
        )
        # serve_forever closes the socket when it ends; this covers a thread that never ran.
        self.addCleanup(self.server.close)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, timeout=5)
        self.addCleanup(self.stop_server)
        # listen() runs in the thread; connecting before it would be refused.
        self.assertTrue(self.server.listening.wait(timeout=5), "server did not start listening")
        self.connect()

    def stop_server(self):
        """Send ``stop`` over a fresh connection; the test's own socket is closed by now."""
        if not self.thread.is_alive():
            return
        try:
            self.connect()
            self.login_as_admin("teardown")
            self.request("stop")
        finally:
            self.server.running = False  # fallback: the accept loop exits within a second

    def connect(self, cafile=TEST_CERT):
        raw_sock = socket.create_connection(self.server.address, timeout=5)
        try:
            self.sock = make_client_context(cafile).wrap_socket(raw_sock, server_hostname=HOST)
        except ssl.SSLError:
            raw_sock.close()
            raise
        self.addCleanup(self.sock.close)
        self.sock_file = self.sock.makefile("rb")
        self.addCleanup(self.sock_file.close)

    def disconnect(self):
        """Close the current client, so the single-client server accepts the next one."""
        self.sock_file.close()
        self.sock.close()

    def request(self, command, args=None):
        message = {"command": command}
        if args is not None:
            message["args"] = args
        send_message(self.sock, message)
        return receive_message(self.sock_file)

    def register(self, username="alice", password="secret123"):
        return self.request("register", {"username": username, "password": password})

    def login(self, username="alice", password="secret123"):
        return self.request("login", {"username": username, "password": password})

    def login_as(self, username="alice", password="secret123"):
        """Register (if needed) and log in, so protected commands can be used."""
        self.register(username, password)
        return self.login(username, password)

    def login_as_admin(self, username="root", password="secret123"):
        """Create an admin in the store (if needed) and log in, so admin commands can be used.

        ``register`` only makes users; on a real server the first admin comes from the
        terminal (``admin_setup.py``).
        """
        if username not in self.server.users.users:
            self.server.users.create_user(username, password, role=ROLE_ADMIN)
        return self.login(username, password)

    def test_listening_is_set_only_while_serving(self):
        server = Server(port=0, users=UserStore(self.users_path, iterations=1_000),
                        messages=MessageStore(os.path.join(self.tmp_dir.name, "messages.json")),
                        tls_context=make_server_context(TEST_CERT, TEST_KEY))
        self.assertFalse(server.listening.is_set())  # bound, but listen() not called yet
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.assertTrue(server.listening.wait(timeout=5))
        server.running = False  # the accept loop checks this at least once a second
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(server.listening.is_set())

    def test_uptime(self):
        self.login_as()
        first = self.request("uptime")
        self.assertEqual(first["status"], "ok")
        self.assertEqual(first["command"], "uptime")
        self.assertEqual(set(first["data"]), {"uptime_seconds", "uptime"})
        self.assertGreaterEqual(first["data"]["uptime_seconds"], 0)
        # The arithmetic is tested with a fake clock in HandleRequestTest.

    def test_info(self):
        self.login_as()
        response = self.request("info")
        self.assertEqual(response["data"], {"version": SERVER_VERSION, "created": SERVER_CREATED})

    def test_help_for_a_user_leaves_out_admin_commands(self):
        self.login_as()
        response = self.request("help")
        self.assertEqual(
            set(response["data"]),
            {"register", "login", "logout", "uptime", "info", "help", "send", "inbox"},
        )

    def test_help_for_an_admin_lists_admin_commands(self):
        self.login_as_admin()  # a regular admin: demote is superadmin-only, so it isn't listed
        response = self.request("help")
        self.assertEqual(
            set(response["data"]),
            {"register", "login", "logout", "uptime", "info", "help", "send", "inbox", "stop",
             "users", "promote", "remove"},
        )

    def test_help_logged_out_lists_only_auth_commands(self):
        response = self.request("help")
        self.assertEqual(response["status"], "ok")
        self.assertEqual(set(response["data"]), {"register", "login", "help"})

    def test_invalid_json(self):
        self.login_as()
        self.sock.sendall(b"not json\n")
        response = receive_message(self.sock_file)
        self.assertEqual(response["status"], "error")
        self.assertEqual(self.request("info")["status"], "ok")

    def assert_malformed_line_rejected(self, line):
        """``line`` gets an error reply; this session and the server keep working."""
        self.login_as()
        self.sock.sendall(line + b"\n")
        self.assertEqual(receive_message(self.sock_file)["status"], "error")
        self.assertEqual(self.request("info")["status"], "ok")
        self.disconnect()
        self.assert_server_still_serves()

    def test_invalid_utf8(self):
        self.assert_malformed_line_rejected(b"\xff\xfe not utf-8")

    def test_null_message(self):
        # json.loads("null") is None, which once looked like a closed connection: no reply.
        self.assert_malformed_line_rejected(b"null")

    def test_integer_too_long_to_convert(self):
        # Over the default int-to-str limit of 4300 digits: a plain ValueError, not JSONDecodeError.
        self.assert_malformed_line_rejected(b'{"command": ' + b"1" * 5000 + b"}")

    def test_nesting_too_deep(self):
        # 2000 levels parse fine on Python 3.13; 100 000 raise RecursionError.
        # Python 3.14 limits recursion by C stack size, so keep the depth well past any limit
        # and raise the size limit for this test instead of shrinking the depth to fit it.
        depth = 100_000
        self.server.max_message_size = 2 * depth
        self.assert_malformed_line_rejected(b"[" * depth + b"]" * depth)

    def padded_help(self, size):
        """A ``help`` request exactly ``size`` bytes long (padding in ``args``), plus newline."""
        line = json.dumps({"command": "help", "args": {"pad": ""}})
        line = line.replace('""', '"' + "x" * (size - len(line)) + '"')
        self.assertEqual(len(line.encode(ENCODING)), size)
        return line.encode(ENCODING) + b"\n"

    def test_message_at_size_limit_is_answered(self):
        self.server.max_message_size = 200
        self.sock.sendall(self.padded_help(200))
        self.assertEqual(receive_message(self.sock_file)["status"], "ok")
        self.assertEqual(self.request("help")["status"], "ok")  # the session goes on

    def test_message_over_size_limit_closes_the_connection(self):
        self.server.max_message_size = 200
        with self.assertLogs("server", level="WARNING") as logs:
            self.sock.sendall(self.padded_help(201))
            response = receive_message(self.sock_file)
            with self.assertRaises(ConnectionClosed):
                receive_message(self.sock_file)
        self.assertEqual(response["status"], "error")
        self.assertIn("too long", response["message"])
        self.assertNotIn("help", logs.output[0])  # the content is never logged
        self.disconnect()
        self.assert_server_still_serves()

    def test_tail_of_an_oversized_line_is_never_run(self):
        # Request smuggling: padding up to the limit, then a valid command on the same line.
        # If the session went on, the next read would return just the command and run it.
        self.server.max_message_size = 200
        self.login_as_admin()  # an admin, so a smuggled stop would really stop the server
        self.sock.sendall(b"x" * 201 + b'{"command": "stop"}\n')
        self.assertIn("too long", receive_message(self.sock_file)["message"])
        with self.assertRaises(ConnectionClosed):
            receive_message(self.sock_file)
        self.disconnect()
        self.assert_server_still_serves()
        self.assertTrue(self.thread.is_alive())

    def test_idle_client_is_dropped_and_the_next_one_served(self):
        # The timeout is set during the handshake, so reconnect after lowering it.
        self.server.idle_timeout = 0.5
        self.disconnect()
        self.connect()
        self.login_as()
        with self.assertLogs("server", level="WARNING") as logs:
            started = time.monotonic()
            response = receive_message(self.sock_file)  # send nothing, just wait
            with self.assertRaises(ConnectionClosed):
                receive_message(self.sock_file)
        self.assertLess(time.monotonic() - started, 4)  # well before the client's own 5 s
        self.assertEqual(response["status"], "error")
        self.assertIn("Idle", response["message"])
        self.assertIn("idle", logs.output[0])
        self.disconnect()
        self.assert_server_still_serves()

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

    def test_stop(self):
        self.login_as_admin()
        response = self.request("stop")
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["command"], "stop")
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive())

    def test_stop_without_final_newline_does_not_stop_the_server(self):
        # "No \n, no message": a complete JSON object cut off by a close must not run.
        self.login_as_admin()  # an admin, so the stop would really stop the server if it ran
        with self.assertLogs("server", level="WARNING") as logs:
            self.sock.sendall(b'{"command": "stop"}')
            self.disconnect()
            self.assert_server_still_serves()  # served only after the old session has ended
        self.assertTrue(self.thread.is_alive())
        self.assertIn("unterminated", logs.output[0])
        self.assertNotIn("stop", logs.output[0])  # the content is never logged

    def test_users_over_the_network(self):
        self.register("alice")
        self.login_as_admin()
        data = self.request("users")["data"]
        self.assertEqual(data["total"], 2)
        self.assertEqual({entry["username"] for entry in data["users"]}, {"alice", "root"})

    def test_promote_over_the_network(self):
        self.register("bob")
        self.login_as_admin()
        send_message(self.sock, {"command": "promote", "args": {"username": "nobody"}})
        self.assertEqual(receive_message(self.sock_file)["message"], "No such user")
        send_message(self.sock, {"command": "promote", "args": {"username": "bob"}})
        self.assertEqual(receive_message(self.sock_file)["status"], "ok")  # same session
        self.disconnect()
        self.connect()
        self.login("bob")
        self.assertEqual(self.request("users")["status"], "ok")

    def test_demote_over_the_network(self):
        self.server.users.create_user("chief", "secret123", role=ROLE_ADMIN, protected=True)
        self.server.users.create_user("boss", "secret123", role=ROLE_ADMIN)
        self.login("chief")
        self.assertIn("demote", self.request("help")["data"])
        self.assertEqual(self.request("demote", {"username": "boss"})["status"], "ok")
        self.disconnect()
        self.connect()
        self.login("boss")
        self.assertEqual(self.request("users")["message"], "Admin only")

    def test_remove_over_the_network(self):
        self.register("bob")
        self.login_as_admin()
        self.assertEqual(self.request("remove", {"username": "bob"})["status"], "ok")
        self.disconnect()
        self.connect()
        self.assertEqual(self.login("bob")["message"], "Invalid username or password")

    def test_send_over_the_network(self):
        self.register("bob")
        self.login_as("alice")
        self.assertEqual(
            self.request("send", {"username": "bob", "text": "Zażółć!"})["status"], "ok"
        )
        refused = self.request("send", {"username": "bob", "text": "\x1b[2J"})
        self.assertEqual(refused["status"], "error")
        self.assertEqual(self.request("info")["status"], "ok")  # the session goes on
        stored = self.server.messages.inboxes["bob"]["unread"]
        self.assertEqual([(m["from"], m["text"]) for m in stored], [("alice", "Zażółć!")])
        self.request("logout")
        self.login("bob")
        self.assertEqual(self.request("inbox")["data"], {"unread": 1, "read": []})
        # The control question: the refusal ended nothing, not even for the next client. The
        # cleanup's stop_server connects too, but only while the server thread is alive.
        self.disconnect()
        self.assert_server_still_serves()

    def test_failed_save_keeps_the_session_and_the_server(self):
        tmp_dir = self.users_path + ".tmp"
        os.mkdir(tmp_dir)  # every save fails until it is removed
        with self.assertLogs("server", level="WARNING"):
            response = self.register()
        self.assertEqual(response["status"], "error")
        self.assertEqual(self.request("help")["status"], "ok")  # same session, still served
        os.rmdir(tmp_dir)
        self.disconnect()
        self.assert_server_still_serves()  # a new client, and saving works again
        self.assertTrue(self.thread.is_alive())

    def test_stop_by_a_user_is_refused_and_the_session_goes_on(self):
        self.login_as()
        response = self.request("stop")
        self.assertEqual(response, {"status": "error", "command": "stop", "message": "Admin only"})
        self.assertEqual(self.request("info")["status"], "ok")  # same session, still served
        self.assertTrue(self.thread.is_alive())

    def assert_server_still_serves(self):
        self.connect()
        self.assertEqual(self.login_as()["status"], "ok")

    def test_plain_tcp_client_gets_no_reply(self):
        self.disconnect()
        with self.assertLogs("server", level="WARNING") as logs:
            with socket.create_connection(self.server.address, timeout=5) as plain:
                port = plain.getsockname()[1]
                plain.sendall(b'{"command": "help"}\n')
                received = b""
                try:
                    while chunk := plain.recv(4096):
                        received += chunk
                except (ConnectionError, socket.timeout):
                    pass  # the server drops the connection after the failed handshake
            self.assertNotIn(b"status", received)  # at most a binary TLS alert, never JSON
            self.assert_server_still_serves()
        # Match this client's port: the client from setUp may log its own warning first.
        failures = [line for line in logs.output if f"TLS handshake failed: {HOST}:{port} " in line]
        self.assertEqual(len(failures), 1, logs.output)

    def test_second_client_times_out_while_the_server_is_busy(self):
        # The client from setUp holds the only slot. The second one's TCP connect succeeds
        # from the backlog, but its handshake waits for an accept() that doesn't come.
        port = self.server.address[1]
        output = io.StringIO()
        with mock.patch("client.PORT", port), mock.patch("client.HANDSHAKE_WAIT_TIMEOUT", 0.2):
            with contextlib.redirect_stdout(output):
                started = time.monotonic()
                second = client.connect(make_client_context(TEST_CERT))
                waited = time.monotonic() - started
        self.assertIsNone(second)
        self.assertIn("No answer from the server within 0.2 s - it may be busy", output.getvalue())
        self.assertLess(waited, 3, "the handshake limit was not applied")
        # Once the first client leaves, the server accepts the abandoned connection, fails
        # its handshake (a warning) and still serves the next client.
        with self.assertLogs("server", level="WARNING") as logs:
            self.disconnect()
            self.assert_server_still_serves()
        self.assertTrue(any("TLS handshake failed" in line for line in logs.output), logs.output)

    def test_client_trusting_other_certificate_rejects_server(self):
        self.disconnect()
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.connect(cafile=OTHER_CERT)
        self.assert_server_still_serves()

    def test_silent_client_does_not_block_server(self):
        self.disconnect()
        with mock.patch("server.TLS_HANDSHAKE_TIMEOUT", 0.2):
            silent = socket.create_connection(self.server.address, timeout=5)
            # Sends nothing; after the handshake timeout the server moves on to the next client.
            self.assert_server_still_serves()
        silent.close()

    def test_client_reset_does_not_stop_server(self):
        # Orders the events so it's the reply (a real send) that hits the reset, not a read:
        # the server reads the request, then waits until the client has reset the connection.
        request_read, reset_sent = threading.Event(), threading.Event()

        def send_after_reset(sock, message):
            request_read.set()
            reset_sent.wait(timeout=5)
            send_message(sock, message)

        with mock.patch("server.send_message", send_after_reset):
            send_message(self.sock, {"command": "help"})
            self.assertTrue(request_read.wait(timeout=5))
            # SO_LINGER on with a 0 s timeout: close() sends RST instead of FIN.
            # struct linger is two ints on POSIX but two u_shorts on Windows.
            linger_format = "HH" if sys.platform == "win32" else "ii"
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack(linger_format, 1, 0))
            self.disconnect()  # without reading the reply
            reset_sent.set()
            self.assert_server_still_serves()

    def test_connect_and_disconnect_are_logged_at_info(self):
        self.disconnect()
        with self.assertLogs("server", level="INFO") as logs:
            self.connect()
            port = self.sock.getsockname()[1]
            # TLS 1.3: the client is done once it has sent its last handshake message, while the
            # server still has to read it. A reply proves the server got that far; disconnecting
            # without one can abort the server's handshake.
            self.request("help")
            self.disconnect()
            # One client at a time: this answer proves the server finished with the last one.
            self.assert_server_still_serves()
        self.assertIn(f"INFO:server:Client connected: {HOST}:{port}", logs.output)
        self.assertIn(f"INFO:server:Client disconnected: {HOST}:{port}", logs.output)

    def test_logs_never_contain_passwords(self):
        password = "do-not-log-me-123"
        self.disconnect()
        with self.assertLogs("server", level="DEBUG") as logs:
            self.connect()
            self.register("alice", password)
            self.login("alice", "wrong-do-not-log-me")
            self.login("alice", password)
            self.disconnect()
            self.connect()
            self.request("help")
        output = "\n".join(logs.output)
        self.assertNotIn(password, output)
        self.assertNotIn("wrong-do-not-log-me", output)


if __name__ == "__main__":
    unittest.main()
