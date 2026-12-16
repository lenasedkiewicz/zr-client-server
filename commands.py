"""What each command does: access levels, the command table and the handlers.

Every command has an access level: ``public`` (help, register, login), ``user`` (any
logged-in account), ``admin`` or ``superadmin`` (the protected first admin). A new
connection starts logged out, so only the public commands work until the client logs in.

Nothing here knows about sockets: ``server.py`` reads a request, passes it to
``CommandHandler.handle_request`` and sends back the dict it returns.
"""

import datetime
import logging
import time

from config import (
    MAX_LISTED_USERS,
    MAX_PRIVATE_MESSAGE_CHARS,
    ROLE_ADMIN,
    SERVER_CREATED,
    SERVER_VERSION,
)
from users import StorageError, UserExistsError

# A child of the "server" logger, so whatever listens to that one (the tests) gets these
# records too. When server.py runs as a script, both reach the root logger it configures.
logger = logging.getLogger("server.commands")
logger.addHandler(logging.NullHandler())  # importing stays silent, as in server.py

# Who may run a command. Only these four grant anything: any other value denies.
ACCESS_PUBLIC = "public"  # anyone, logged in or not
ACCESS_USER = "user"  # any logged-in account
ACCESS_ADMIN = "admin"  # a logged-in account whose stored role is admin
ACCESS_SUPERADMIN = "superadmin"  # the admin whose "protected" is true (UserStore.is_protected)


class CommandHandler:
    """Runs decoded requests against the stores; ``Server`` owns the connections."""

    def __init__(self, users, messages, login_throttle, stop, clock=time.monotonic):
        """``stop`` is called with no arguments when an admin runs ``stop``."""
        self.users = users
        self.messages = messages
        self.login_throttle = login_throttle
        self.stop = stop
        # Monotonic: a system clock moved back (NTP, a manual change) must not make uptime
        # negative. Injectable so tests can move time forward without sleeping.
        self.clock = clock
        self.start_time = self.clock()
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
        self.stop()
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
