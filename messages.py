"""Private message storage: each user's unread and read messages, kept in a JSON file.

Separate from ``users.json`` on purpose: saving a message never rewrites the file with the
password hashes, so a messaging bug can't damage the accounts.
"""

import datetime
import json

from config import (
    ENCODING,
    MAX_PRIVATE_MESSAGE_CHARS,
    MAX_UNREAD_MESSAGES,
    MESSAGE_PREVIEW_CHARS,
    MESSAGES_FILE,
    MESSAGES_FILE_MODE,
)
from storage import StorageError, write_json_atomic

# Printed under a MessagesFileError by both entry points (server.py, run.py), which then exit.
BROKEN_MESSAGES_HINT = (
    f"Fix or restore {MESSAGES_FILE}, or move it away to start with no messages."
)
# Printed by server.py under a StorageError from the start-up clean-up, which then exits.
MESSAGES_SAVE_FAILED_HINT = (
    f"Check that the server may write {MESSAGES_FILE} and the folder it is in, then start again."
)

# What every message has; a read message has a "number" as well.
MESSAGE_FIELDS = ("from", "sent", "text")
INBOX_FIELDS = {"next_number", "unread", "read"}


class MessagesFileError(Exception):
    """The messages file exists but can't be used: unreadable, not JSON, or the wrong shape.

    Raised at load time, so the server refuses to start instead of failing at the first
    request that touches a bad inbox. The message names the file and the first problem.
    """


class MessageStore:
    def __init__(self, path=MESSAGES_FILE, now=datetime.datetime.now):
        self.path = path
        self.now = now  # the wall clock, for display only; injectable for the tests
        self.inboxes = self._load()

    def _load(self):
        """Read the file and check its shape; return ``{}`` if it doesn't exist yet.

        Like ``users.json``, a file this program wrote is still input when it's read back.
        Raises ``MessagesFileError`` naming the file and, for a bad inbox, its owner.
        """
        try:
            with open(self.path, encoding=ENCODING) as f:
                inboxes = json.load(f)
        except FileNotFoundError:
            return {}
        except OSError as error:  # a folder in its place, no read permission
            raise MessagesFileError(f"{self.path} can't be read: {error}") from error
        except (ValueError, RecursionError) as error:
            # As in users.py: decode errors are ValueErrors, JSON nested too deeply is not.
            raise MessagesFileError(
                f"{self.path} can't be parsed as UTF-8 JSON: {error}"
            ) from error
        if not isinstance(inboxes, dict):
            raise MessagesFileError(f"{self.path} must hold a JSON object of inboxes")
        for username, inbox in inboxes.items():
            if not self._is_valid_inbox(inbox):
                raise MessagesFileError(
                    f"{self.path}: inbox '{username}' is not a valid inbox (needs exactly "
                    '"next_number" (a whole number from 1), "unread" and "read" lists of flat '
                    'messages with printable "from", "sent" and "text", and each read message '
                    'a different whole "number" from 1 to below "next_number")'
                )
        return inboxes

    @staticmethod
    def _is_valid_message(message):
        """Return True if ``message`` is flat and has the printable fields every message has.

        Printable, because they end up in a reader's terminal (see ``check_text``). The limits
        on length and number are not checked: lowering one must not stop the server's start.
        """
        if not isinstance(message, dict):
            return False
        # Flat, so no part of the file can be too deep for _save (see users.py).
        if any(isinstance(value, (dict, list)) for value in message.values()):
            return False
        # Set by forget_user. Only true is written, so any other value means a bad file.
        if "sender_removed" in message and message["sender_removed"] is not True:
            return False
        values = [message.get(field) for field in MESSAGE_FIELDS]
        return all(isinstance(value, str) and value.isprintable() for value in values)

    @classmethod
    def _is_valid_inbox(cls, inbox):
        """Return True if ``inbox`` has exactly the inbox fields, with usable values.

        Read numbers must be unique and below ``next_number``: the next ``read`` hands out
        ``next_number``, and a number must never point at two messages.
        """
        if not isinstance(inbox, dict) or set(inbox) != INBOX_FIELDS:
            return False
        next_number = inbox["next_number"]
        # bool is a subclass of int, so true would pass as 1 without the explicit check.
        if type(next_number) is not int or next_number < 1:
            return False
        unread, read = inbox["unread"], inbox["read"]
        if not isinstance(unread, list) or not isinstance(read, list):
            return False
        if not all(cls._is_valid_message(message) for message in unread + read):
            return False
        numbers = [message.get("number") for message in read]
        if any(type(number) is not int or not 1 <= number < next_number for number in numbers):
            return False
        return len(set(numbers)) == len(numbers)

    @staticmethod
    def check_text(text):
        """Raise ``ValueError`` with a user-facing message unless ``text`` may be sent.

        One user's text is printed in another user's terminal, where an escape code could
        clear the screen or fake a prompt (CWE-150). ``isprintable`` refuses control
        characters, line breaks, direction overrides and lone surrogates.
        """
        if not isinstance(text, str) or not 1 <= len(text) <= MAX_PRIVATE_MESSAGE_CHARS:
            raise ValueError(f"Message must be 1-{MAX_PRIVATE_MESSAGE_CHARS} characters")
        if not text.isprintable():
            raise ValueError("Message contains a character that can't be used")

    def deliver(self, sender, recipient, text):
        """Add a message to ``recipient``'s unread ones; return False if the inbox is full.

        The caller checks the text (``check_text``) and that the recipient has an account.
        Raises ``StorageError`` if the file can't be written; the message is then not stored.
        """
        inbox = self.inboxes.get(recipient)
        if inbox is not None and len(inbox["unread"]) >= MAX_UNREAD_MESSAGES:
            return False
        is_new = inbox is None
        if is_new:
            inbox = self.inboxes[recipient] = {"next_number": 1, "unread": [], "read": []}
        sent = self.now().isoformat(timespec="seconds")
        inbox["unread"].append({"from": sender, "sent": sent, "text": text})
        try:
            self._save()
        except StorageError:
            inbox["unread"].pop()  # memory matches the file again
            if is_new:
                del self.inboxes[recipient]
            raise
        return True

    def summary(self, username):
        """Return ``username``'s unread count and the start of each read message.

        Unread messages are only counted: opening them is a separate step. Each entry is built
        from chosen fields, so anything else stored with a message stays out of the reply.
        """
        inbox = self.inboxes.get(username)
        if inbox is None:
            return {"unread": 0, "read": []}
        return {
            "unread": len(inbox["unread"]),
            "read": [self._preview(message) for message in inbox["read"]],
        }

    @staticmethod
    def _preview(message):
        """Return what ``summary`` shows of one read message."""
        text = message["text"]
        if len(text) > MESSAGE_PREVIEW_CHARS:
            text = text[:MESSAGE_PREVIEW_CHARS] + "…"
        entry = {
            "number": message["number"],
            "from": message["from"],
            "sent": message["sent"],
            "preview": text,
        }
        if message.get("sender_removed") is True:
            entry["sender_removed"] = True  # the name may belong to someone else by now
        return entry

    def forget_user(self, username):
        """Drop everything kept under the removed account ``username``; save if anything changed.

        Its inbox goes, and the messages it sent stay with their readers, marked
        ``"sender_removed": true``: once someone registers the name again, they must not look
        as if the new owner wrote them. Raises ``StorageError`` if the file can't be written.
        Unlike the users store, memory is then **not** put back: the account is already gone,
        so the old inbox would wait for whoever takes the name next. The next save that works
        writes the file without it.
        """
        self._forget({username})

    def drop_orphans(self, usernames):
        """Forget every name that has data here but no account in ``usernames``; return them.

        For the start-up: ``remove`` saves ``users.json`` first, so a crash before the second
        save leaves the removed account's inbox, and the senders unmarked. Returns the names
        sorted, ``[]`` (and no write) when there was nothing to do. Raises ``StorageError``
        like ``forget_user``.
        """
        gone = {owner for owner in self.inboxes if owner not in usernames}
        for message in self._all_messages():
            if message["from"] not in usernames and message.get("sender_removed") is not True:
                gone.add(message["from"])
        self._forget(gone)
        return sorted(gone)

    def _all_messages(self):
        """Yield every message in every inbox, unread and read."""
        for inbox in self.inboxes.values():
            yield from inbox["unread"]
            yield from inbox["read"]

    def _forget(self, gone):
        """Drop the inboxes of the names in ``gone`` and mark what they sent; save if changed."""
        changed = False
        for username in gone:
            if self.inboxes.pop(username, None) is not None:
                changed = True
        for message in self._all_messages():
            if message["from"] in gone and message.get("sender_removed") is not True:
                message["sender_removed"] = True
                changed = True
        if changed:
            self._save()

    def _save(self):
        """Write ``self.inboxes`` to the file; raise ``StorageError`` if that fails.

        Owner-only, like ``users.json``: the messages are private. Each caller decides what to
        do in memory when this raises.
        """
        write_json_atomic(self.path, self.inboxes, MESSAGES_FILE_MODE)
