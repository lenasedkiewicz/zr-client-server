"""User account storage: salted PBKDF2 password hashes kept in a JSON file.

Passwords are never stored. Each user gets a random salt, and the file keeps
``pbkdf2_hmac("sha256", password, salt, iterations)``. Checking a password means
hashing it again with the same salt and comparing the results in constant time.
"""

import hashlib
import hmac
import json
import os
import re
import secrets

from config import (
    ENCODING,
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


class UserStore:
    def __init__(self, path=USERS_FILE, iterations=PBKDF2_ITERATIONS):
        self.path = path
        self.iterations = iterations
        self.users = self._load()

    def _load(self):
        try:
            with open(self.path, encoding=ENCODING) as f:
                return json.load(f)
        except FileNotFoundError:
            return {}

    def _save(self):
        # Write to a temporary file and swap it in, so a crash mid-write
        # never leaves a half-written users file behind.
        tmp_path = self.path + ".tmp"
        # Create the file owner-only (0o600) from the start, so the hashes are never
        # readable by other users, not even briefly. On Windows this only sets the
        # read-only flag; access there is governed by ACLs. The umask can only remove bits.
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, USERS_FILE_MODE)
        with os.fdopen(fd, "w", encoding=ENCODING) as f:
            json.dump(self.users, f, indent=2)
        os.replace(tmp_path, self.path)

    @staticmethod
    def _hash(password, salt, iterations):
        return hashlib.pbkdf2_hmac("sha256", password.encode(ENCODING), salt, iterations)

    def create_user(self, username, password, role=ROLE_USER):
        """Add a new user.

        Raises ``ValueError`` with a user-facing message on bad input, and its subclass
        ``UserExistsError`` when the username is taken.
        """
        if not isinstance(username, str) or not re.fullmatch(USERNAME_PATTERN, username):
            raise ValueError("Username must be 3-32 characters: letters, digits or _")
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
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
        self._save()

    def role_of(self, username):
        """Return the stored role of ``username``, or ``None`` if there is no such account.

        The value is returned as stored, so the caller compares it with a known role and
        anything else (a typo, ``null``, a list) never matches one.
        """
        record = self.users.get(username) if isinstance(username, str) else None
        return record.get("role") if isinstance(record, dict) else None

    def has_admin(self):
        """Return True if at least one account has the admin role."""
        return any(record.get("role", ROLE_USER) == ROLE_ADMIN for record in self.users.values())

    def verify_password(self, username, password):
        """Return True if ``username`` exists and ``password`` matches its stored hash."""
        record = self.users.get(username) if isinstance(username, str) else None
        if record is None or not isinstance(password, str):
            # Hash anyway, so an unknown username takes as long as a wrong password
            # and response times don't reveal which usernames exist.
            self._hash(str(password), bytes(SALT_BYTES), self.iterations)
            return False
        expected = bytes.fromhex(record["hash"])
        actual = self._hash(password, bytes.fromhex(record["salt"]), record["iterations"])
        return hmac.compare_digest(expected, actual)
