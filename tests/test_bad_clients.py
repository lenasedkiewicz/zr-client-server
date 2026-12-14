"""Clients that send bad lines, stay silent, vanish or don't speak TLS: the server goes on."""

import contextlib
import io
import json
import os
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import client
from client import make_client_context
from config import ENCODING, HOST
from messages import MessageStore
from protocol import ConnectionClosed, MessageTooLong, receive_message, send_message
from server import Server, make_server_context
from tests.support import OTHER_CERT, TEST_CERT, TEST_KEY, NetworkTestCase
from users import UserStore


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


class BadClientTest(NetworkTestCase):
    """The same over a real connection, and the next client is still served."""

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


if __name__ == "__main__":
    unittest.main()
