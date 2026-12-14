"""The server end to end: version, commands over a real connection, stop and logging.

The other server tests are split by subject: test_requests, test_admin_commands,
test_message_commands (no sockets), test_server_accounts, test_bad_clients,
test_server_lifecycle and test_server_main. Shared fixtures live in tests/support.py.
"""

import os
import re
import threading
import unittest

from config import HOST, ROLE_ADMIN, SERVER_CREATED, SERVER_VERSION
from messages import MessageStore
from protocol import receive_message, send_message
from server import Server, make_server_context
from tests.support import TEST_CERT, TEST_KEY, NetworkTestCase
from users import UserStore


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


class ServerTest(NetworkTestCase):
    """Commands over a real connection, with TLS and a server thread."""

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
        # The arithmetic is tested with a fake clock in test_requests (RequestTest).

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

    def test_stop(self):
        self.login_as_admin()
        response = self.request("stop")
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["command"], "stop")
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive())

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
