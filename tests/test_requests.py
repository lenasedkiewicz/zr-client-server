"""Request handling without sockets: the request's shape, access levels, register and login."""

import os
import tempfile
import unittest
from unittest import mock

from config import ROLE_ADMIN, ROLE_USER, SERVER_CREATED, SERVER_VERSION
from messages import MessageStore
from server import Server, make_server_context
from tests.support import TEST_CERT, TEST_KEY, HandlerTestCase
from users import UserStore


class RequestTest(HandlerTestCase):
    """What every request goes through, whatever the command."""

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
        response = server.handler.handle_request({"command": "uptime"}, {"user": "alice"})
        self.assertEqual(response["data"], {"uptime_seconds": 3625.5, "uptime": "1:00:25"})

    def test_handler_value_error_becomes_error_reply(self):
        response = self.handle({"command": "login", "args": {"username": 42}}, user=None)
        self.assertEqual(response, {
            "status": "error", "command": "login", "message": "Invalid username or password",
        })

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


class AccessTest(HandlerTestCase):
    """Who may run a command: login, the admin role, and levels or roles the check doesn't know."""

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
        handler, description, _ = self.server.handler.commands["info"]
        self.server.handler.commands["info"] = (handler, description, "Admin")  # not "admin"
        response = self.handle({"command": "info"}, user="root")
        self.assertEqual(response, {"status": "error", "command": "info", "message": "Permission denied"})
        self.assertNotIn("info", self.handle({"command": "help"}, user="root")["data"])

    def test_unknown_role_is_not_an_admin(self):
        for role in ("Admin", "superadmin", None, ["admin"]):
            with self.subTest(role=role):
                self.server.users.users["odd"] = {"role": role}
                self.assertEqual(self.handle({"command": "stop"}, user="odd")["message"], "Admin only")


class AccountRequestTest(HandlerTestCase):
    """``register`` and ``login``: replies that don't tell names apart, and failed saves."""

    def test_register_taken_name_gets_the_same_reply(self):
        first = self.register("alice", "secret123")
        taken = self.register("alice", "other-pass1")
        self.assertEqual(first["status"], "ok")
        self.assertEqual(taken, first)  # nothing in the reply tells the two apart
        # The existing account is untouched: its password still works, the new one doesn't.
        self.assertTrue(self.server.users.verify_password("alice", "secret123"))
        self.assertFalse(self.server.users.verify_password("alice", "other-pass1"))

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


if __name__ == "__main__":
    unittest.main()
