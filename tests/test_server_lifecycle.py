"""The listening socket: always closed, and never shared with a second server."""

import os
import socket
import tempfile
import threading
import unittest
from unittest import mock

from messages import MessageStore
from server import Server, make_server_context
from tests.support import TEST_CERT, TEST_KEY
from users import UserStore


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


if __name__ == "__main__":
    unittest.main()
