"""The admin commands without sockets: ``users``, ``promote``, ``demote`` and ``remove``.

What each change writes to ``users.json`` is tested in ``test_users``; here, who may run it
and what the reply says.
"""

import json
import os
import unittest
from unittest import mock

import server as server_module  # "server" is taken: tests use it for Server instances
from config import ENCODING, MAX_MESSAGE_SIZE, ROLE_ADMIN, ROLE_USER
from messages import MessageStore
from tests.support import HandlerTestCase


class UsersCommandTest(HandlerTestCase):
    def test_users_lists_accounts_for_an_admin(self):
        self.add_user("root", ROLE_ADMIN)
        self.server.users.users["root"]["protected"] = True
        self.add_user("alice")
        self.add_user("boss", ROLE_ADMIN)
        response = self.handle({"command": "users"}, user="root")
        self.assertEqual(response, {"status": "ok", "command": "users", "data": {
            "total": 3,
            "users": [  # file order: the order the accounts were created
                {"username": "root", "role": ROLE_ADMIN, "protected": True},
                {"username": "alice", "role": ROLE_USER, "protected": False},
                {"username": "boss", "role": ROLE_ADMIN, "protected": False},
            ],
        }})

    def test_users_never_shows_secrets(self):
        # An allowlist: exactly these keys, so a field added to the record later can't leak.
        self.add_user("root", ROLE_ADMIN)
        self.add_user("alice")
        for entry in self.handle({"command": "users"}, user="root")["data"]["users"]:
            with self.subTest(entry=entry["username"]):
                self.assertEqual(set(entry), {"username", "role", "protected"})

    def test_users_is_admin_only(self):
        self.add_user("alice")
        response = self.handle({"command": "users"}, user="alice")
        self.assertEqual(response, {"status": "error", "command": "users", "message": "Admin only"})
        self.assertEqual(self.handle({"command": "info"}, user="alice")["status"], "ok")
        self.assertIn("Login required", self.handle({"command": "users"}, user=None)["message"])

    def test_users_list_is_capped_but_total_counts_all(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("alice")
        self.add_user("bob")
        with mock.patch.object(server_module, "MAX_LISTED_USERS", 2):
            data = self.handle({"command": "users"}, user="root")["data"]
        self.assertEqual(data["total"], 3)
        self.assertEqual([entry["username"] for entry in data["users"]], ["root", "alice"])

    def test_a_full_users_reply_fits_in_one_message(self):
        # Guard for MAX_LISTED_USERS: the longest possible reply must stay under the client's
        # MAX_MESSAGE_SIZE, or listing users would end the admin's own session.
        records = self.server.users.users
        for number in range(server_module.MAX_LISTED_USERS):
            records[f"{number:03d}".ljust(32, "x")] = {"role": ROLE_ADMIN, "protected": True}
        records["root"] = {"role": ROLE_ADMIN}
        response = self.handle({"command": "users"}, user="root")
        self.assertEqual(len(response["data"]["users"]), server_module.MAX_LISTED_USERS)
        self.assertLess(len(json.dumps(response).encode(ENCODING)), MAX_MESSAGE_SIZE)


class PromoteCommandTest(HandlerTestCase):
    def promote(self, username, by="root"):
        return self.handle({"command": "promote", "args": {"username": username}}, user=by)

    def test_admin_promotes_a_user(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.assertEqual(self.handle({"command": "users"}, user="bob")["message"], "Admin only")
        self.assertEqual(self.promote("bob"), {
            "status": "ok", "command": "promote", "data": {"message": "bob is now an admin"},
        })
        # The very next request: no new login, no restart.
        self.assertEqual(self.handle({"command": "users"}, user="bob")["status"], "ok")

    def test_promote_is_admin_only(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        refused = self.promote("bob", by="bob")  # yourself: the obvious attack
        self.assertEqual(refused, {"status": "error", "command": "promote", "message": "Admin only"})
        self.assertIn("Login required", self.promote("bob", by=None)["message"])
        self.assertEqual(self.server.users.role_of("bob"), ROLE_USER)

    def test_promote_refuses_a_bad_target(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        before = json.dumps(self.server.users.users)
        for target, message in (
            ("nobody", "No such user"),
            ("BOB", "No such user"),  # usernames are case-sensitive
            (None, "No such user"),
            (["bob"], "No such user"),  # not hashable: a dict lookup would raise TypeError
            ({"bob": 1}, "No such user"),
            ("root", "root is already an admin"),
        ):
            with self.subTest(target=target):
                self.assertEqual(self.promote(target), {
                    "status": "error", "command": "promote", "message": message,
                })
        no_args = self.handle({"command": "promote"}, user="root")
        self.assertEqual(no_args["message"], "No such user")
        self.assertEqual(json.dumps(self.server.users.users), before)

    def test_failed_save_leaves_the_user_unpromoted(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.break_saves()
        with self.assertLogs("server", level="WARNING"):
            response = self.promote("bob")
        self.assertIn("could not save", response["message"])
        self.assertEqual(self.handle({"command": "users"}, user="bob")["message"], "Admin only")


class DemoteCommandTest(HandlerTestCase):
    def demote(self, username, by="root"):
        return self.handle({"command": "demote", "args": {"username": username}}, user=by)

    def test_superadmin_demotes_an_admin(self):
        self.add_superadmin()
        self.add_user("boss", ROLE_ADMIN)
        self.server.running = True
        self.assertEqual(self.demote("boss"), {
            "status": "ok", "command": "demote", "data": {"message": "boss is now a regular user"},
        })
        # The very next request: an open session loses the role at once.
        self.assertEqual(self.handle({"command": "stop"}, user="boss")["message"], "Admin only")
        self.assertTrue(self.server.running)
        self.assertEqual(self.handle({"command": "info"}, user="boss")["status"], "ok")

    def test_demote_is_superadmin_only(self):
        self.add_superadmin()
        self.add_user("boss", ROLE_ADMIN)
        self.add_user("chief", ROLE_ADMIN)
        self.add_user("alice")
        for by, target in (
            ("boss", "chief"),  # admins can't demote each other
            ("boss", "boss"),  # nor themselves
            ("boss", "root"),
            ("alice", "boss"),
            ("ghost", "boss"),  # an account missing from the store
        ):
            with self.subTest(by=by, target=target):
                self.assertEqual(self.demote(target, by=by), {
                    "status": "error", "command": "demote", "message": "Superadmin only",
                })
        self.assertIn("Login required", self.demote("boss", by=None)["message"])
        # A stray flag on a regular admin is not "true", so it grants nothing.
        self.server.users.users["boss"]["protected"] = "true"
        self.assertEqual(self.demote("chief", by="boss")["message"], "Superadmin only")
        for name in ("root", "boss", "chief"):
            self.assertEqual(self.server.users.role_of(name), ROLE_ADMIN)

    def test_demote_refuses_a_bad_target(self):
        self.add_superadmin()
        self.add_user("bob")
        before = json.dumps(self.server.users.users)
        for target, message in (
            ("nobody", "No such user"),
            ("ROOT", "No such user"),  # usernames are case-sensitive
            (None, "No such user"),
            (["bob"], "No such user"),
            ({"bob": 1}, "No such user"),
            ("bob", "bob is not an admin"),
            ("root", "The superadmin can't be demoted"),  # even by themselves
        ):
            with self.subTest(target=target):
                self.assertEqual(self.demote(target), {
                    "status": "error", "command": "demote", "message": message,
                })
        no_args = self.handle({"command": "demote"}, user="root")
        self.assertEqual(no_args["message"], "No such user")
        self.assertEqual(json.dumps(self.server.users.users), before)

    def test_failed_save_leaves_the_admin_in_place(self):
        self.add_superadmin()
        self.add_user("boss", ROLE_ADMIN)
        self.break_saves()
        with self.assertLogs("server", level="WARNING"):
            response = self.demote("boss")
        self.assertIn("could not save", response["message"])
        self.assertEqual(self.handle({"command": "users"}, user="boss")["status"], "ok")


class RemoveCommandTest(HandlerTestCase):
    def remove(self, username, by="root"):
        return self.handle({"command": "remove", "args": {"username": username}}, user=by)

    def test_admin_removes_a_user(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.assertEqual(self.remove("bob"), {
            "status": "ok", "command": "remove", "data": {"message": "bob has been removed"},
        })
        self.assertEqual(self.login_reply("bob")["message"], "Invalid username or password")
        with open(self.server.users.path, encoding=ENCODING) as f:
            self.assertEqual(list(json.load(f)), ["root"])

    def test_remove_takes_the_messages_with_the_account(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.add_user("alice")
        sent = {"from": "bob", "sent": "2026-12-01T10:15:00", "text": "Hi!"}
        self.server.messages.inboxes.update({
            "bob": {"next_number": 1, "unread": [dict(sent, **{"from": "alice"})], "read": []},
            "alice": {"next_number": 1, "unread": [sent], "read": []},
        })
        self.assertEqual(self.remove("bob")["status"], "ok")
        reloaded = MessageStore(self.server.messages.path)
        self.assertNotIn("bob", reloaded.inboxes)
        self.assertIs(reloaded.inboxes["alice"]["unread"][0]["sender_removed"], True)

    def test_remove_with_a_failed_messages_save_still_removes(self):
        # The account is gone either way, so the reply is ok and says what is left on disk.
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.server.messages.inboxes["bob"] = {"next_number": 1, "unread": [], "read": []}
        os.mkdir(self.server.messages.path + ".tmp")  # every save of messages.json fails
        with self.assertLogs("server", level="WARNING") as logs:
            response = self.remove("bob")
        self.assertEqual(response["status"], "ok")
        self.assertIn("could not be deleted from disk yet", response["data"]["message"])
        self.assertNotIn("bob", self.server.users.users)
        self.assertNotIn("bob", self.server.messages.inboxes)  # gone from memory at once
        self.assertIn("messages.json", logs.output[0])
        self.assertEqual(self.handle({"command": "help"}, user="root")["status"], "ok")

    def test_remove_is_admin_only(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("alice")
        self.add_user("bob")
        refused = self.remove("bob", by="alice")
        self.assertEqual(refused, {"status": "error", "command": "remove", "message": "Admin only"})
        self.assertIn("Login required", self.remove("bob", by=None)["message"])
        self.assertIn("bob", self.server.users.users)

    def test_remove_refuses_a_bad_target(self):
        self.add_superadmin()
        self.add_user("boss", ROLE_ADMIN)
        self.add_user("bob")
        before = json.dumps(self.server.users.users)
        for by, target, message in (
            ("root", "nobody", "No such user"),
            ("root", "BOB", "No such user"),  # usernames are case-sensitive
            ("root", None, "No such user"),
            ("root", ["bob"], "No such user"),
            ("root", {"bob": 1}, "No such user"),
            ("root", "boss", "Admins can't be removed"),
            ("root", "root", "Admins can't be removed"),  # the superadmin, even by itself
            ("boss", "boss", "Admins can't be removed"),  # nor any admin by themselves
            ("boss", "root", "Admins can't be removed"),
        ):
            with self.subTest(by=by, target=target):
                self.assertEqual(self.remove(target, by=by), {
                    "status": "error", "command": "remove", "message": message,
                })
        no_args = self.handle({"command": "remove"}, user="root")
        self.assertEqual(no_args["message"], "No such user")
        self.assertEqual(json.dumps(self.server.users.users), before)

    def test_removed_name_is_registered_again_without_a_lockout(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        throttle = self.server.login_throttle
        for _ in range(throttle.max_failures):
            self.login_reply("bob", "wrong-pass1")
        self.assertIn("Too many failed logins", self.login_reply("bob")["message"])
        self.remove("bob")
        self.register("bob", "new-pass123")  # someone else now
        self.assertEqual(self.login_reply("bob", "new-pass123")["status"], "ok")

    def test_failed_save_leaves_the_user_and_the_lockout(self):
        self.add_user("root", ROLE_ADMIN)
        self.add_user("bob")
        self.login_reply("bob", "wrong-pass1")
        self.break_saves()
        with self.assertLogs("server", level="WARNING"):
            response = self.remove("bob")
        self.assertIn("could not save", response["message"])
        self.assertIn("bob", self.server.users.users)
        self.assertEqual(self.server.login_throttle.failures["bob"], 1)


if __name__ == "__main__":
    unittest.main()
