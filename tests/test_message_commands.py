"""``send`` and ``inbox`` without sockets. The store itself is tested in ``test_messages``."""

import os
import unittest

from config import MAX_PRIVATE_MESSAGE_CHARS, MAX_UNREAD_MESSAGES
from messages import MessageStore
from tests.support import HandlerTestCase


class MessageCommandsTest(HandlerTestCase):
    def send(self, username, text, by="alice"):
        args = {"username": username, "text": text}
        return self.handle({"command": "send", "args": args}, user=by)

    def unread(self, username):
        inbox = MessageStore(self.server.messages.path).inboxes.get(username)
        return [(m["from"], m["text"]) for m in inbox["unread"]] if inbox else []

    def test_send_stores_the_message_for_the_recipient(self):
        self.add_user("alice")
        self.add_user("bob")
        self.assertEqual(self.send("bob", "Cześć!"), {
            "status": "ok", "command": "send", "data": {"message": "Message sent to bob"},
        })
        self.assertEqual(self.send("alice", "note to self")["status"], "ok")
        self.assertEqual(self.unread("bob"), [("alice", "Cześć!")])
        self.assertEqual(self.unread("alice"), [("alice", "note to self")])

    def test_send_takes_the_sender_from_the_session(self):
        # A "from" in the request must not let anyone write as somebody else.
        self.add_user("alice")
        self.add_user("bob")
        args = {"username": "bob", "text": "hi", "from": "root"}
        self.handle({"command": "send", "args": args}, user="alice")
        self.assertEqual(self.unread("bob"), [("alice", "hi")])

    def test_send_needs_a_login(self):
        self.add_user("bob")
        self.assertIn("Login required", self.send("bob", "hi", by=None)["message"])
        self.assertEqual(self.unread("bob"), [])

    def test_full_inbox_and_unknown_user_get_the_same_reply(self):
        self.add_user("alice")
        self.add_user("bob")
        for _ in range(MAX_UNREAD_MESSAGES):
            self.assertEqual(self.send("bob", "hi")["status"], "ok")
        full = self.send("bob", "one too many")
        self.assertEqual(full, {
            "status": "error", "command": "send",
            "message": "Inbox is full or user does not exist",
        })
        for unknown in ("nobody", "BOB", "", None, 42, ["bob"], {"bob": 1}):
            with self.subTest(unknown=unknown):
                self.assertEqual(self.send(unknown, "hi"), full)
        self.assertEqual(len(self.unread("bob")), MAX_UNREAD_MESSAGES)
        self.assertEqual(list(self.server.messages.inboxes), ["bob"])  # none for unknown names

    def test_send_to_an_account_without_a_role_works(self):
        # A record from before roles existed is a regular user, so it can get messages.
        self.add_user("alice")
        self.add_user("bob")
        del self.server.users.users["bob"]["role"]
        self.assertEqual(self.send("bob", "hi")["status"], "ok")

    def test_bad_text_gets_the_same_error_for_any_recipient(self):
        # Checked before the recipient, so the reply can't tell whether the name exists.
        self.add_user("alice")
        self.add_user("bob")
        for text in (None, ["hi"], "", "x" * (MAX_PRIVATE_MESSAGE_CHARS + 1), "\x1b[2J", "a\nb"):
            with self.subTest(text=ascii(text)[:20]):
                response = self.send("bob", text)
                self.assertEqual(response["status"], "error")
                self.assertIn("Message", response["message"])
                self.assertEqual(self.send("nobody", text), response)
        self.assertEqual(self.unread("bob"), [])

    def test_failed_send_is_not_stored_and_the_server_goes_on(self):
        self.add_user("alice")
        self.add_user("bob")
        os.mkdir(self.server.messages.path + ".tmp")  # every save of messages.json fails
        with self.assertLogs("server", level="WARNING") as logs:
            response = self.send("bob", "a private text")
        self.assertIn("could not save", response["message"])
        self.assertNotIn("private", logs.output[0])  # the text is never logged
        self.assertEqual(self.server.messages.inboxes, {})
        self.assertEqual(self.handle({"command": "info"})["status"], "ok")

    def test_inbox_shows_only_the_callers_messages(self):
        self.add_user("alice")
        self.add_user("bob")
        self.add_superadmin()
        self.server.messages.inboxes["bob"] = {"next_number": 2, "unread": [], "read": [
            {"from": "alice", "sent": "2026-12-01T10:15:00", "text": "for bob", "number": 1},
        ]}
        self.send("bob", "also for bob")
        empty = {"status": "ok", "command": "inbox", "data": {"unread": 0, "read": []}}
        # A name in args is ignored, so nobody can ask for another inbox, not even an admin.
        for user in ("alice", "root"):
            for args in ({}, {"username": "bob"}):
                with self.subTest(user=user, args=args):
                    request = {"command": "inbox", "args": args}
                    self.assertEqual(self.handle(request, user=user), empty)
        self.assertEqual(self.handle({"command": "inbox"}, user="bob")["data"], {
            "unread": 1,
            "read": [{"number": 1, "from": "alice", "sent": "2026-12-01T10:15:00",
                      "preview": "for bob"}],
        })

    def test_inbox_needs_a_login(self):
        response = self.handle({"command": "inbox"}, user=None)
        self.assertIn("Login required", response["message"])


if __name__ == "__main__":
    unittest.main()
