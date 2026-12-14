"""User account storage: salted PBKDF2 password hashes kept in a JSON file.

Passwords are never stored. Each user gets a random salt, and the file keeps
``pbkdf2_hmac("sha256", password, salt, iterations)``. Checking a password means
hashing it again with the same salt and comparing the results in constant time.
"""

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets

from config import (
    ENCODING,
    MAX_PBKDF2_ITERATIONS,
    MIN_PASSWORD_LENGTH,
    PBKDF2_ITERATIONS,
    ROLE_ADMIN,
    ROLE_USER,
    USERNAME_PATTERN,
    USERS_FILE,
    USERS_FILE_MODE,
)

SALT_BYTES = 16


class UserExistsError(ValueError):
    """The username is taken. A ValueError, so a local caller can show its message as is.

    The server catches it separately and replies as if the account had been created, so a
    client can't use ``register`` to find out which usernames exist.
    """


class StorageError(Exception):
    """The users file couldn't be written; the change was undone in memory.

    Raised for any ``OSError`` while saving (a read-only file or folder, a full disk), which
    stays available as ``__cause__``. Deliberately not a ``ValueError``: the server turns a
    ``ValueError``'s message into a reply, and this message names a file path.
    """


class UsersFileError(Exception):
    """The users file exists but can't be used: unreadable, not JSON, or the wrong shape.

    Raised at load time, so the server refuses to start instead of failing at the first
    request that touches a bad record. The message names the file and the first problem.
    """


class UserStore:
    def __init__(self, path=USERS_FILE, iterations=PBKDF2_ITERATIONS):
        self.path = path
        self.iterations = iterations
        self.users = self._load()

    def _load(self):
        """Read the file and check its shape; return ``{}`` if it doesn't exist yet.

        A file this program wrote is still input when it's read back: a hand edit, a bug or
        a bad disk can break it. Checking here, once, means every later reader can trust a
        record, and a broken file stops the start-up instead of a request. Raises
        ``UsersFileError`` naming the file and the first problem.
        """
        try:
            with open(self.path, encoding=ENCODING) as f:
                users = json.load(f)
        except FileNotFoundError:
            return {}
        except OSError as error:  # a folder in its place, no read permission
            raise UsersFileError(f"{self.path} can't be read: {error}") from error
        except (ValueError, RecursionError) as error:
            # JSONDecodeError and UnicodeDecodeError are ValueErrors. JSON nested too deeply
            # is a RecursionError, i.e. a RuntimeError: run.py's "no terminal" clause would take it.
            raise UsersFileError(f"{self.path} can't be parsed as UTF-8 JSON: {error}") from error
        if not isinstance(users, dict):
            raise UsersFileError(f"{self.path} must hold a JSON object of accounts")
        for username, record in users.items():
            if not self._is_valid_record(record):
                raise UsersFileError(
                    f"{self.path}: account '{username}' is not a valid record "
                    '(needs a hex "salt" and "hash", a whole "iterations" from 1 to '
                    f"{MAX_PBKDF2_ITERATIONS}, and no nested lists or objects)"
                )
        return users

    @staticmethod
    def _is_valid_record(record):
        """Return True if ``record`` is flat and has what ``verify_password`` can use.

        ``role`` and ``protected`` may hold any single value: an odd one grants nothing, and
        admins see it as stored in ``users``.
        """
        if not isinstance(record, dict):
            return False
        # Flat, as create_user writes it: JSON can be shallow enough to load but too deep for
        # _save, whose indented json.dump recurses in Python, with a lower limit.
        if any(isinstance(value, (dict, list)) for value in record.values()):
            return False
        iterations = record.get("iterations")
        # bool is a subclass of int, so true would pass as 1 without the explicit check.
        if type(iterations) is not int or not 1 <= iterations <= MAX_PBKDF2_ITERATIONS:
            return False
        for field in ("salt", "hash"):
            value = record.get(field)
            if not isinstance(value, str):
                return False
            try:
                bytes.fromhex(value)
            except ValueError:
                return False
        return True

    def _save(self):
        """Write ``self.users`` to the file; raise ``StorageError`` if that fails.

        Callers change ``self.users`` first and undo the change when this raises, so memory
        always matches the file. On any failure the temporary file is deleted: it holds every
        password hash.
        """
        # Write to a temporary file and swap it in, so a crash mid-write
        # never leaves a half-written users file behind.
        tmp_path = self.path + ".tmp"
        try:
            # Create the file owner-only (0o600) from the start, so the hashes are never
            # readable by other users, not even briefly. On Windows this only sets the
            # read-only flag; access there is governed by ACLs. The umask can only remove bits.
            fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, USERS_FILE_MODE)
            # From here on the temporary file is ours to clean up, after Ctrl+C too.
            try:
                with os.fdopen(fd, "w", encoding=ENCODING) as f:
                    json.dump(self.users, f, indent=2)
                os.replace(tmp_path, self.path)
            except BaseException:
                # The with block has closed the file; Windows can't delete an open one. Best
                # effort: if this fails too, the first error is still the one to report.
                with contextlib.suppress(OSError):
                    os.remove(tmp_path)
                raise
        except OSError as error:
            raise StorageError(f"Could not save {self.path}: {error}") from error

    def _replace_record(self, username, record):
        """Swap in a new record for an existing account and save; undo it if that fails.

        ``record`` must be a new dict, not the stored one changed in place, so the old one is
        still there to put back.
        """
        previous = self.users[username]
        self.users[username] = record
        try:
            self._save()
        except StorageError:
            self.users[username] = previous  # memory matches the file again
            raise

    @staticmethod
    def _is_encodable(password):
        """Return True if ``_hash`` can encode ``password``.

        A Python string may hold half of a UTF-16 pair (a lone surrogate): JSON can carry one,
        and ``getpass`` on Windows returns an emoji as two. UTF-8 can't encode them.
        """
        try:
            password.encode(ENCODING)
        except UnicodeEncodeError:
            return False
        return True

    @staticmethod
    def _hash(password, salt, iterations):
        return hashlib.pbkdf2_hmac("sha256", password.encode(ENCODING), salt, iterations)

    def create_user(self, username, password, role=ROLE_USER, protected=False):
        """Add a new user. ``protected=True`` marks the superadmin (only ``admin_setup`` does).

        Raises ``ValueError`` with a user-facing message on bad input, and its subclass
        ``UserExistsError`` when the username is taken. Raises ``StorageError`` if the file
        can't be written; the account is then not created.
        """
        if not isinstance(username, str) or not re.fullmatch(USERNAME_PATTERN, username):
            raise ValueError("Username must be 3-32 characters: letters, digits or _")
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
        # Checked here because UnicodeEncodeError is a ValueError too: callers would show its
        # internal text to the user as if we had written it.
        if not self._is_encodable(password):
            raise ValueError("Password contains a character that can't be used")
        # Hash before the existence check, so a taken name costs the same PBKDF2 work as a
        # free one and the response time doesn't reveal which usernames exist.
        salt = secrets.token_bytes(SALT_BYTES)
        password_hash = self._hash(password, salt, self.iterations)
        if username in self.users:
            raise UserExistsError(f"User already exists: {username}")
        self.users[username] = {
            "salt": salt.hex(),
            "hash": password_hash.hex(),
            # Stored per user, so the default can be raised later without breaking old accounts.
            "iterations": self.iterations,
            "role": role,
        }
        if protected:
            # In the same save as the account, so a crash can't leave the admin unmarked.
            self.users[username]["protected"] = True
        try:
            self._save()
        except StorageError:
            del self.users[username]  # undo, so a login can't use an account the file lacks
            raise

    def role_of(self, username):
        """Return the stored role of ``username``, or ``None`` if there is no such account.

        The value is returned as stored, so the caller compares it with a known role and
        anything else (a typo, ``null``) never matches one.
        """
        record = self.users.get(username) if isinstance(username, str) else None
        return None if record is None else record.get("role")

    def is_protected(self, username):
        """Return True if ``username`` is the superadmin: an admin whose ``protected`` is true.

        Deny by default: only the JSON value ``true`` on an admin counts. ``"true"``, ``1``,
        ``null``, or the flag on a regular user mean "not protected".
        """
        record = self.users.get(username) if isinstance(username, str) else None
        return (
            record is not None
            and record.get("role") == ROLE_ADMIN
            and record.get("protected") is True
        )

    def mark_superadmin(self):
        """Mark the first admin in the file as protected if no account is; return its name.

        Upgrades a users file written before the flag existed. Returns ``None``, and doesn't
        write the file, when an account is already protected or there is no admin. JSON
        objects load in file order, so "first" is the first admin in ``users.json``. Raises
        ``StorageError`` if the file can't be written; the record is then left as it was.
        """
        if any(self.is_protected(name) for name in self.users):
            return None
        for name, record in self.users.items():
            if record.get("role") == ROLE_ADMIN:
                self._replace_record(name, {**record, "protected": True})
                return name
        return None

    def promote(self, username):
        """Make the regular user ``username`` an admin.

        Raises ``ValueError`` with a user-facing message if there is no such account or its
        role isn't ``user``, and ``StorageError`` if the file can't be written; the record is
        then left as it was. The caller checks who may promote.
        """
        record = self.users.get(username) if isinstance(username, str) else None
        if record is None:
            raise ValueError("No such user")
        role = record.get("role", ROLE_USER)
        if role == ROLE_ADMIN:
            raise ValueError(f"{username} is already an admin")
        if role != ROLE_USER:  # a hand-edited file: deny by default
            raise ValueError(f"{username} has an unknown role: only a regular user can be promoted")
        # A stray "protected" does nothing on a user, but would make this admin a superadmin.
        kept = {field: value for field, value in record.items() if field != "protected"}
        self._replace_record(username, {**kept, "role": ROLE_ADMIN})

    def demote(self, username):
        """Make the admin ``username`` a regular user.

        Raises ``ValueError`` with a user-facing message if there is no such account, it
        isn't an admin, or it is the superadmin (nobody may demote that one, itself included),
        and ``StorageError`` if the file can't be written; the record is then left as it was.
        The caller checks who may demote.
        """
        record = self.users.get(username) if isinstance(username, str) else None
        if record is None:
            raise ValueError("No such user")
        if self.is_protected(username):
            raise ValueError("The superadmin can't be demoted")
        if record.get("role") != ROLE_ADMIN:  # a user, no role, or a hand-edited one
            raise ValueError(f"{username} is not an admin")
        # Any "protected" left here isn't true (that is the superadmin): drop it as noise.
        kept = {field: value for field, value in record.items() if field != "protected"}
        self._replace_record(username, {**kept, "role": ROLE_USER})

    def remove(self, username):
        """Delete the regular user ``username``.

        Raises ``ValueError`` with a user-facing message if there is no such account or it
        isn't a regular user (admins and the superadmin can't be removed, so neither can the
        calling admin), and ``StorageError`` if the file can't be written; the account is
        then left in place. The caller checks who may remove, and clears data kept elsewhere.
        """
        record = self.users.get(username) if isinstance(username, str) else None
        if record is None:
            raise ValueError("No such user")
        role = record.get("role", ROLE_USER)
        if role == ROLE_ADMIN:
            raise ValueError("Admins can't be removed")
        if role != ROLE_USER:  # a hand-edited file: deny by default
            raise ValueError(f"{username} has an unknown role: only a regular user can be removed")
        # A new dict, not del: undoing a del would put the account back at the end, and the
        # file order matters (mark_superadmin protects the first admin in it).
        previous = self.users
        self.users = {name: kept for name, kept in previous.items() if name != username}
        try:
            self._save()
        except StorageError:
            self.users = previous  # memory matches the file again
            raise

    def list_accounts(self):
        """Return ``{"username", "role", "protected"}`` for each account, in file order.

        Built from an allowlist of fields, never by copying a record: the hash, the salt and
        any field added later stay out. The role is shown as stored; ``protected`` follows
        ``is_protected``.
        """
        return [
            {"username": name, "role": record.get("role"), "protected": self.is_protected(name)}
            for name, record in self.users.items()
        ]

    def has_admin(self):
        """Return True if at least one account has the admin role."""
        return any(record.get("role", ROLE_USER) == ROLE_ADMIN for record in self.users.values())

    def verify_password(self, username, password):
        """Return True if ``username`` exists and ``password`` matches its stored hash."""
        record = self.users.get(username) if isinstance(username, str) else None
        usable = isinstance(password, str) and self._is_encodable(password)
        if record is None or not usable:
            # Hash anyway, so an unknown username takes as long as a wrong password
            # and response times don't reveal which usernames exist.
            self._hash(password if usable else "", bytes(SALT_BYTES), self.iterations)
            return False
        expected = bytes.fromhex(record["hash"])
        actual = self._hash(password, bytes.fromhex(record["salt"]), record["iterations"])
        return hmac.compare_digest(expected, actual)
