"""Shared by the server tests: the test certificates and two base classes.

Not a test module: its name doesn't start with "test", so discovery doesn't load it on its
own, and the base classes have no tests of their own to run.
"""

import os
import socket
import ssl
import tempfile
import threading
import unittest

from client import make_client_context
from config import HOST, ROLE_ADMIN, ROLE_USER
from messages import MessageStore
from protocol import receive_message, send_message
from server import Server, make_server_context
from throttle import LoginThrottle
from users import UserStore

# Test-only certificates (see tests/certs/README.md) - never used outside the tests.
CERTS_DIR = os.path.join(os.path.dirname(__file__), "certs")
TEST_CERT = os.path.join(CERTS_DIR, "test-server.crt")
TEST_KEY = os.path.join(CERTS_DIR, "test-server.key")
OTHER_CERT = os.path.join(CERTS_DIR, "other.crt")


class HandlerTestCase(unittest.TestCase):
    """Call ``CommandHandler.handle_request`` directly: no thread, no TLS, no client connection."""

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
        return self.server.handler.handle_request(request, {"user": user})

    def register(self, username="alice", password="secret123"):
        args = {"username": username, "password": password}
        return self.handle({"command": "register", "args": args}, user=None)

    def break_saves(self):
        """Make every save of the users file fail, as a read-only folder or a full disk would.

        A directory where the temporary file goes makes the real ``os.open`` fail, on
        Windows and Linux alike, with no mock.
        """
        os.mkdir(self.server.users.path + ".tmp")

    def add_user(self, username, role=ROLE_USER):
        self.server.users.create_user(username, "secret123", role=role)

    def add_superadmin(self, username="root"):
        self.server.users.create_user(username, "secret123", role=ROLE_ADMIN, protected=True)

    def login_reply(self, username, password="secret123"):
        args = {"username": username, "password": password}
        return self.handle({"command": "login", "args": args}, user=None)


class NetworkTestCase(unittest.TestCase):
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

    def assert_server_still_serves(self):
        self.connect()
        self.assertEqual(self.login_as()["status"], "ok")
