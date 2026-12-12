"""TCP server with user accounts that answers commands with JSON.

Every command has an access level: ``public`` (help, register, login), ``user`` (any
logged-in account), ``admin`` or ``superadmin`` (the protected first admin). A new
connection starts logged out, so only the public commands work until the client logs in.

Every connection is wrapped in TLS; the server refuses to start without a certificate.
"""

import datetime
import errno
import logging
import socket
import ssl
import sys
import threading
import time

from admin_setup import BROKEN_FILE_HINT, SAVE_FAILED_HINT, ensure_admin
from config import (
    CLIENT_IDLE_TIMEOUT,
    HOST,
    LOG_FORMAT,
    LOG_LEVEL,
    MAX_LISTED_USERS,
    MAX_MESSAGE_SIZE,
    MAX_PRIVATE_MESSAGE_CHARS,
    MESSAGES_FILE,
    PORT,
    ROLE_ADMIN,
    SERVER_CREATED,
    SERVER_VERSION,
    TLS_CERT_FILE,
    TLS_HANDSHAKE_TIMEOUT,
    TLS_KEY_FILE,
)
from messages import (
    BROKEN_MESSAGES_HINT,
    MESSAGES_SAVE_FAILED_HINT,
    MessageStore,
    MessagesFileError,
)
from protocol import ConnectionClosed, MessageTooLong, receive_message, send_message
from throttle import LoginThrottle
from users import StorageError, UserExistsError, UserStore, UsersFileError

logger = logging.getLogger(__name__)
# Importing this module must stay silent: without a handler here, Python's last-resort
# handler would print warnings to stderr in anything that imports it (the tests).
logger.addHandler(logging.NullHandler())

# Who may run a command. Only these four grant anything: any other value denies.
ACCESS_PUBLIC = "public"  # anyone, logged in or not
ACCESS_USER = "user"  # any logged-in account
ACCESS_ADMIN = "admin"  # a logged-in account whose stored role is admin
ACCESS_SUPERADMIN = "superadmin"  # the admin whose "protected" is true (UserStore.is_protected)

OPENSSL_COMMAND = (
    'MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes '
    f'-keyout {TLS_KEY_FILE} -out {TLS_CERT_FILE} -days 365 -subj "/CN=localhost" '
    '-addext "subjectAltName=IP:127.0.0.1,DNS:localhost"'
)


def make_server_context(cert_file=TLS_CERT_FILE, key_file=TLS_KEY_FILE):
    """Build the server-side TLS context.

    Raises ``FileNotFoundError`` if a file is missing, ``ssl.SSLError`` if one isn't a usable
    certificate or key (or they don't match), and another ``OSError`` such as
    ``PermissionError`` if one can't be read.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_file, key_file)
    return context


class Server:
    def __init__(
        self,
        host=HOST,
        port=PORT,
        users=None,
        messages=None,
        tls_context=None,
        login_throttle=None,
        max_message_size=MAX_MESSAGE_SIZE,
        idle_timeout=CLIENT_IDLE_TIMEOUT,
        clock=time.monotonic,
    ):
        # Monotonic: a system clock moved back (NTP, a manual change) must not make uptime
        # negative. Injectable so tests can move time forward without sleeping.
        self.clock = clock
        self.start_time = self.clock()
        self.max_message_size = max_message_size
        self.idle_timeout = idle_timeout
        self.users = users if users is not None else UserStore()
        self.messages = messages if messages is not None else MessageStore()
        self.login_throttle = login_throttle if login_throttle is not None else LoginThrottle()
        # Built before binding, so a missing certificate never leaves a socket open.
        self.tls_context = tls_context if tls_context is not None else make_server_context()
        self.running = False
        # Set once listen() has run, so callers (the tests) know they can connect.
        self.listening = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # Same name, different meaning. On POSIX, SO_REUSEADDR only allows a quick restart
            # while old connections sit in TIME_WAIT; a second listener is still refused. On
            # Windows it lets another socket bind this port while we listen, and connections
            # reach either one, so there SO_EXCLUSIVEADDRUSE (Windows-only) forbids sharing.
            # socket.create_server makes the same split.
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind((host, port))
            # Actual address - differs from the requested one when port=0 (used by tests).
            self.address = self.sock.getsockname()
        except BaseException:
            # The caller never gets a Server to close, so the half-built socket is ours to close.
            self.sock.close()
            raise
        # name -> (handler, description, access level)
        self.commands = {
            "register": (
                self.cmd_register, "Creates a user account: register <username>", ACCESS_PUBLIC,
            ),
            "login": (self.cmd_login, "Logs in to an account: login <username>", ACCESS_PUBLIC),
            "logout": (self.cmd_logout, "Logs out of the current account", ACCESS_USER),
            "uptime": (
                self.cmd_uptime, "Returns how long the server has been running", ACCESS_USER,
            ),
            "info": (
                self.cmd_info, "Returns the server version and its creation date", ACCESS_USER,
            ),
            "send": (
                self.cmd_send,
                f"Sends a private message (up to {MAX_PRIVATE_MESSAGE_CHARS} characters): "
                "send <username> <text>",
                ACCESS_USER,
            ),
            "inbox": (
                self.cmd_inbox, "Shows your unread count and your read messages", ACCESS_USER,
            ),
            "help": (self.cmd_help, "Returns the list of commands you can use now", ACCESS_PUBLIC),
            "stop": (self.cmd_stop, "Stops both the server and the client", ACCESS_ADMIN),
            "users": (
                self.cmd_users,
                f"Lists accounts with their role (the first {MAX_LISTED_USERS}, and the total)",
                ACCESS_ADMIN,
            ),
            "promote": (self.cmd_promote, "Makes a user an admin: promote <username>", ACCESS_ADMIN),
            "demote": (
                self.cmd_demote,
                "Makes an admin a regular user: demote <username>",
                ACCESS_SUPERADMIN,
            ),
            "remove": (
                self.cmd_remove,
                "Deletes a regular user's account: remove <username>",
                ACCESS_ADMIN,
            ),
        }

    def may_run(self, level, session):
        """Return True if the session may run a command with access level ``level``.

        The only place that decides access: ``handle_request`` enforces it and ``help``
        lists with it, so the two can't disagree. Deny by default: a level not handled
        here grants nothing. The role is looked up in the store on every call, not kept
        in the session, so a role change counts on the caller's next request.
        """
        if level == ACCESS_PUBLIC:
            return True
        user = session["user"]
        if user is None:
            return False
        if level == ACCESS_USER:
            return True
        if level == ACCESS_ADMIN:
            return self.users.role_of(user) == ROLE_ADMIN
        if level == ACCESS_SUPERADMIN:
            return self.users.is_protected(user)
        return False

    def cmd_uptime(self, args, session):
        seconds = self.clock() - self.start_time
        return {
            "uptime_seconds": round(seconds, 2),
            "uptime": str(datetime.timedelta(seconds=int(seconds))),
        }

    def cmd_info(self, args, session):
        return {"version": SERVER_VERSION, "created": SERVER_CREATED}

    def cmd_help(self, args, session):
        return {
            name: description
            for name, (_, description, level) in self.commands.items()
            if self.may_run(level, session)
        }

    def cmd_register(self, args, session):
        username = args.get("username")
        try:
            self.users.create_user(username, args.get("password"))
        except UserExistsError:
            # Same reply as a new account: a client can't use register to test which
            # usernames exist, just as login gives one error for both cases.
            pass
        return {"message": f"If '{username}' was free, the account is ready. Log in to continue."}

    def cmd_login(self, args, session):
        if session["user"] is not None:
            raise ValueError(f"Already logged in as {session['user']}, logout first")
        username = args.get("username")
        if not isinstance(username, str):
            raise ValueError("Invalid username or password")
        # Checked before hashing: a locked-out username costs no PBKDF2 work.
        self.login_throttle.check(username)
        if not self.users.verify_password(username, args.get("password")):
            self.login_throttle.record_failure(username)
            # Same message for unknown user and wrong password: don't reveal which usernames exist.
            raise ValueError("Invalid username or password")
        self.login_throttle.record_success(username)
        session["user"] = username
        return {"message": f"Logged in as {username}", "username": username}

    def cmd_logout(self, args, session):
        username, session["user"] = session["user"], None
        return {"message": f"Logged out {username}"}

    def cmd_users(self, args, session):
        accounts = self.users.list_accounts()
        # Capped so the reply always fits in one message (MAX_LISTED_USERS in config.py).
        return {"total": len(accounts), "users": accounts[:MAX_LISTED_USERS]}

    def cmd_promote(self, args, session):
        username = args.get("username")
        self.users.promote(username)
        return {"message": f"{username} is now an admin"}

    def cmd_demote(self, args, session):
        username = args.get("username")
        self.users.demote(username)
        return {"message": f"{username} is now a regular user"}

    def cmd_remove(self, args, session):
        username = args.get("username")
        self.users.remove(username)
        # Only after the account is gone: anyone may register the name now, and a new owner
        # must not start locked out or part-way to a lockout, or find old messages.
        self.login_throttle.forget(username)
        # users.json was saved first, so a crash here leaves only messages with no account,
        # which the next start drops (MessageStore.drop_orphans).
        try:
            self.messages.forget_user(username)
        except StorageError as error:
            # Not "nothing was changed": the account is gone. The store has dropped the data
            # in memory anyway, and its next save that works writes the file without it.
            logger.warning("Removed an account, but could not save the messages file: %s", error)
            return {"message": f"{username} has been removed. Their messages could not be "
                               "deleted from disk yet; they will be at the next save"}
        return {"message": f"{username} has been removed"}

    def cmd_send(self, args, session):
        # The text first: its errors must not depend on whether the recipient exists.
        text = args.get("text")
        self.messages.check_text(text)
        recipient = args.get("username")
        # One reply for both, so a refusal doesn't tell an unknown name from a full inbox.
        # (A message that is accepted does confirm the name: README "Known gaps".)
        if not self.users.exists(recipient) or not self.messages.deliver(
            session["user"], recipient, text
        ):
            raise ValueError("Inbox is full or user does not exist")
        return {"message": f"Message sent to {recipient}"}

    def cmd_inbox(self, args, session):
        # Only ever the caller's own: no name is read from the request, so there is none to check.
        return self.messages.summary(session["user"])

    def cmd_stop(self, args, session):
        self.running = False
        return {"message": "Server stopping"}

    def handle_request(self, request, session):
        """Build the response dict for a single decoded request.

        ``session`` holds per-connection state: ``{"user": <username or None>}``.
        """
        if not isinstance(request, dict) or not isinstance(request.get("command"), str):
            return {"status": "error", "message": 'Request must be {"command": "<name>"}'}
        args = request.get("args", {})
        if not isinstance(args, dict):
            return {"status": "error", "message": '"args" must be a JSON object'}
        name = request["command"].strip().lower()
        if name not in self.commands:
            return {"status": "error", "message": f"Unknown command: {name}"}
        handler, _, level = self.commands[name]
        if not self.may_run(level, session):
            if session["user"] is None:
                # Logged out: logging in is the useful advice, whatever the level.
                message = "Login required: use 'login <username>' or 'register <username>'"
            elif level == ACCESS_ADMIN:
                message = "Admin only"
            elif level == ACCESS_SUPERADMIN:
                message = "Superadmin only"
            else:
                message = "Permission denied"  # an unknown level: refused, and not "admin only"
            return {"status": "error", "command": name, "message": message}
        try:
            data = handler(args, session)
        except ValueError as error:
            return {"status": "error", "command": name, "message": str(error)}
        except StorageError as error:
            # Every store method that can raise this here has undone its change, so nothing
            # happened and the session goes on. MessageStore.forget_user doesn't undo, so
            # cmd_remove catches its error itself: "Nothing was changed" would be untrue.
            # The details (the path, the OS error) are for the operator's log, not the reply.
            # Only the command name is logged: the request may carry a password.
            logger.warning("Could not save during '%s': %s", name, error)
            return {
                "status": "error",
                "command": name,
                "message": "The server could not save the change. Nothing was changed; "
                           "try again later",
            }
        return {"status": "ok", "command": name, "data": data}

    def handle_client(self, conn, addr):
        """Serve one client until it disconnects or sends ``stop``.

        A network error (``OSError``, which includes ``ConnectionError`` and ``ssl.SSLError``)
        on a read *or* a send ends only this connection; it never reaches ``serve_forever``.
        """
        session = {"user": None}  # every connection starts logged out
        with conn, conn.makefile("rb") as conn_file:
            while self.running:
                try:
                    request = receive_message(conn_file, self.max_message_size)
                except ConnectionClosed as closed:
                    if closed.discarded:
                        self.reject_unterminated_message(conn, addr, closed.discarded)
                    return  # the client hung up: the session is over either way
                except MessageTooLong:
                    # The rest of the line is still unread: reading on would run its tail as
                    # the next request, so this session ends here.
                    self.reject_oversized_message(conn, addr)
                    return
                except TimeoutError:
                    # Before ``except OSError``: a timeout is an OSError, but not a lost
                    # connection. Never read again: after a timeout the makefile() stream may
                    # hold part of a line, and CPython refuses further reads from it anyway.
                    self.drop_idle_client(conn, addr)
                    return
                except (ValueError, RecursionError):
                    # A malformed line (bad UTF-8, bad JSON, too-long int, too-deep nesting)
                    # rejects only that message: the line is already consumed, so the session
                    # goes on. Only build the reply here: an error raised inside a handler
                    # would skip the sibling ``except OSError`` and escape.
                    response = {
                        "status": "error",
                        "message": "Invalid message: expected one line of UTF-8 JSON",
                    }
                except OSError as error:
                    logger.warning("Connection lost: %s:%s (%s)", addr[0], addr[1], error)
                    return
                else:
                    response = self.handle_request(request, session)  # rejects non-objects
                try:
                    send_message(conn, response)
                except OSError as error:
                    logger.warning("Connection lost: %s:%s (%s)", addr[0], addr[1], error)
                    return

    def reject_unterminated_message(self, conn, addr, discarded):
        """Log a message cut off by the client's close, and tell the client if it still listens.

        Logs only the size, never the bytes: a cut-off ``login`` or ``register`` carries a
        password. A client that only half-closed (``shutdown(SHUT_WR)``) can still read the
        reply, but one that fully closed is gone.
        """
        logger.warning(
            "Dropped an unterminated message: %s:%s (%d bytes, no final newline)",
            addr[0], addr[1], discarded,
        )
        self.send_last_error(conn, addr, "Incomplete message: no final newline, so it was not run")

    def reject_oversized_message(self, conn, addr):
        """Log a line over the size limit and tell the client why the connection closes.

        Logs only the limit, never the bytes, for the same reason as an unterminated message.
        """
        logger.warning(
            "Dropped a message over %d bytes: %s:%s (connection closed)",
            self.max_message_size, addr[0], addr[1],
        )
        self.send_last_error(
            conn,
            addr,
            f"Message too long: the limit is {self.max_message_size} bytes, connection closed",
        )

    def drop_idle_client(self, conn, addr):
        """Log a client that sent nothing for ``idle_timeout`` seconds and tell it why it goes."""
        logger.warning(
            "Dropped an idle client: %s:%s (no message for %s s)",
            addr[0], addr[1], self.idle_timeout,
        )
        self.send_last_error(
            conn,
            addr,
            f"Idle too long: no message for {self.idle_timeout} s, connection closed",
        )

    def send_last_error(self, conn, addr, message):
        """Send a final error reply before the connection closes, as a best effort.

        The client may already be gone, so a failed send is expected and logged at DEBUG
        instead of as a second warning.
        """
        try:
            send_message(conn, {"status": "error", "message": message})
        except OSError as error:
            logger.debug("Could not send the reply to %s:%s (%s)", addr[0], addr[1], error)

    def tls_handshake(self, conn, addr):
        """Wrap an accepted connection in TLS; return ``None`` if the handshake fails.

        Each accepted connection is wrapped, not the listening socket, so one bad client
        (plain TCP, wrong certificate, silence) only affects itself.
        """
        conn.settimeout(TLS_HANDSHAKE_TIMEOUT)
        try:
            tls_conn = self.tls_context.wrap_socket(conn, server_side=True)
        except OSError as error:
            logger.warning("TLS handshake failed: %s:%s (%s)", addr[0], addr[1], error)
            conn.close()
            return None
        # Every later read and send waits at most this long, so a silent client can't hold
        # the only slot for ever (``handle_client`` drops it on ``TimeoutError``).
        tls_conn.settimeout(self.idle_timeout)
        return tls_conn

    def close(self):
        """Close the listening socket and free the port; safe to call more than once.

        Like ``socketserver``'s ``server_close()``. ``serve_forever`` calls it when it
        ends, so only a server that never served needs it called by hand (or ``with``).
        """
        self.listening.clear()
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()  # returns None, so an exception from the with block still propagates

    def serve_forever(self):
        self.running = True
        # Everything after the socket exists is inside the try: a failing listen() or
        # settimeout() must still reach the finally that closes it.
        try:
            self.sock.listen()
            self.listening.set()
            # Wake up periodically so Ctrl+C works on Windows, where a blocking accept()
            # is not interrupted by KeyboardInterrupt. Accepted sockets stay blocking.
            self.sock.settimeout(1.0)
            logger.info("Server listening on %s:%s", self.address[0], self.address[1])
            while self.running:
                try:
                    conn, addr = self.sock.accept()
                except socket.timeout:
                    continue
                tls_conn = self.tls_handshake(conn, addr)
                if tls_conn is None:
                    continue
                logger.info("Client connected: %s:%s", addr[0], addr[1])
                self.handle_client(tls_conn, addr)
                logger.info("Client disconnected: %s:%s", addr[0], addr[1])
        except KeyboardInterrupt:
            logger.info("Interrupted")
        finally:
            self.close()
            logger.info("Server stopped")


def main():
    """Start the server from the command line; exit with code 1 if it can't start."""
    # Two steps, two try blocks: loading the certificate and binding the port both raise
    # OSError, so one except clause couldn't tell "fix the files" from "free the port".
    try:
        tls_context = make_server_context()
    except FileNotFoundError:
        # Fail closed: never fall back to plain text.
        print(f"TLS certificate or key not found ({TLS_CERT_FILE}, {TLS_KEY_FILE}).")
        print("Create them once (Git Bash) in the project folder:")
        print(f"  {OPENSSL_COMMAND}")
        sys.exit(1)
    except OSError as error:
        # The files exist but can't be loaded. ssl.SSLError: corrupt, not PEM, or a key that
        # doesn't match the certificate. PermissionError: no read permission, or a directory.
        print(f"TLS certificate or key can't be used ({TLS_CERT_FILE}, {TLS_KEY_FILE}): {error}")
        print("Check that both are readable files, or create them again (Git Bash) "
              "in the project folder:")
        print(f"  {OPENSSL_COMMAND}")
        sys.exit(1)
    # Loaded before binding, each in its own try: an unreadable users or messages file is an
    # OSError too, which the bind error handling below would report as a port problem.
    try:
        users = UserStore()
    except UsersFileError as error:
        print(error)
        print(BROKEN_FILE_HINT)
        sys.exit(1)
    try:
        messages = MessageStore()
    except MessagesFileError as error:
        print(error)
        print(BROKEN_MESSAGES_HINT)
        sys.exit(1)
    try:
        server = Server(
            host=HOST, port=PORT, users=users, messages=messages, tls_context=tls_context
        )
    except OSError as error:
        # bind() failed. Compare the error code, not the text: the OS message is localised
        # (and 10048 on Windows is errno.EADDRINUSE there, so one check covers both systems).
        if error.errno == errno.EADDRINUSE:
            print(f"Could not listen on {HOST}:{PORT}: the port is already in use.")
            print("Another server or program may be running. Stop it, or change PORT in config.py.")
        else:  # e.g. WinError 10013 (a port Windows reserves) or a HOST this machine doesn't have
            print(f"Could not listen on {HOST}:{PORT} ({error}).")
        sys.exit(1)
    # The with block closes the socket on every way out, sys.exit() included.
    with server:
        try:
            ensure_admin(server.users)
        except RuntimeError as error:  # no terminal to ask in (e.g. started in the background)
            print(error)
            sys.exit(1)
        except StorageError as error:
            # Refuse to start: a server that can't save users.json fails at its first register.
            print(error)
            print(SAVE_FAILED_HINT)
            sys.exit(1)
        except (KeyboardInterrupt, EOFError):
            print("\nAdmin setup cancelled - server not started")
            sys.exit(1)
        try:
            dropped = messages.drop_orphans(users.users)
        except StorageError as error:
            # Refuse to start, as for users.json: the next remove would fail the same way.
            print(error)
            print(MESSAGES_SAVE_FAILED_HINT)
            sys.exit(1)
        if dropped:  # left by a crash inside remove, between its two saves
            print(f"{MESSAGES_FILE}: dropped what was kept for accounts that no longer exist: "
                  + ", ".join(dropped))
        server.serve_forever()


if __name__ == "__main__":
    # Only the entry point configures logging; the handlers are the application's choice.
    # Outside main(), so tests that call main() don't add handlers to the root logger.
    logging.basicConfig(level=LOG_LEVEL, format=LOG_FORMAT)
    main()
