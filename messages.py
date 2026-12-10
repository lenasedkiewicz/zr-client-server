"""Private message storage: each user's unread and read messages, kept in a JSON file.

Separate from ``users.json`` on purpose: saving a message never rewrites the file with the
password hashes, so a messaging bug can't damage the accounts.
"""

import json

from config import ENCODING, MESSAGES_FILE, MESSAGES_FILE_MODE
from storage import write_json_atomic

# Printed under a MessagesFileError by both entry points (server.py, run.py), which then exit.
BROKEN_MESSAGES_HINT = (
    f"Fix or restore {MESSAGES_FILE}, or move it away to start with no messages."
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
    def __init__(self, path=MESSAGES_FILE):
        self.path = path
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
                    'messages with string "from", "sent" and "text", and each read message '
                    'a different whole "number" from 1 to below "next_number")'
                )
        return inboxes

    @staticmethod
    def _is_valid_message(message):
        """Return True if ``message`` is flat and has the string fields every message has."""
        if not isinstance(message, dict):
            return False
        # Flat, so no part of the file can be too deep for _save (see users.py).
        if any(isinstance(value, (dict, list)) for value in message.values()):
            return False
        return all(isinstance(message.get(field), str) for field in MESSAGE_FIELDS)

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

    def _save(self):
        """Write ``self.inboxes`` to the file; raise ``StorageError`` if that fails.

        Owner-only, like ``users.json``: the messages are private. Each caller decides what to
        do in memory when this raises.
        """
        write_json_atomic(self.path, self.inboxes, MESSAGES_FILE_MODE)
