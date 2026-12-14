"""``server.main()``: every failed start-up ends with one message, not a traceback."""

import contextlib
import errno
import io
import os
import socket
import tempfile
import unittest
from unittest import mock

import server as server_module  # "server" is taken: tests use it for Server instances
from config import HOST, PORT
from messages import MessagesFileError
from server import make_server_context
from tests.support import TEST_CERT, TEST_KEY
from users import StorageError, UsersFileError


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


if __name__ == "__main__":
    unittest.main()
