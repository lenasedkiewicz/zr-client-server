"""Tests for the messages file: loading a broken one, and messages surviving a restart."""

import json
import os
import tempfile
import unittest

from messages import MessageStore, MessagesFileError


def message(sender="bob", text="Hi!", **extra):
    return {"from": sender, "sent": "2026-12-01T10:15:00", "text": text, **extra}


def inbox(next_number=1, unread=(), read=()):
    return {"next_number": next_number, "unread": list(unread), "read": list(read)}


class LoadMessagesFileTest(unittest.TestCase):
    def setUp(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        self.path = os.path.join(tmp_dir.name, "messages.json")

    def write(self, data):
        with open(self.path, "wb") as f:
            f.write(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))

    def test_missing_file_means_no_messages(self):
        self.assertEqual(MessageStore(self.path).inboxes, {})

    def test_valid_file_loads(self):
        data = {"alice": inbox(4, unread=[message()], read=[message("carol", number=3)])}
        self.write(data)
        self.assertEqual(MessageStore(self.path).inboxes, data)

    def test_messages_survive_a_restart(self):
        store = MessageStore(self.path)
        store.inboxes["alice"] = inbox(2, unread=[message(text="zażółć")], read=[message(number=1)])
        store._save()
        self.assertEqual(MessageStore(self.path).inboxes, store.inboxes)

    def test_broken_file_is_refused_with_a_message(self):
        cases = {
            "invalid JSON": b'{"alice": ',
            "not UTF-8": b"\xff\xfe{}",
            "empty file": b"",
            "a list at the top": [],
            "nesting too deep to parse": b"[" * 100_000 + b"]" * 100_000,
            "an inbox that is a list": {"alice": []},
            "an inbox without read": {"alice": {"next_number": 1, "unread": []}},
            "an inbox with an extra field": {"alice": {**inbox(), "extra": 1}},
            "an inbox whose unread is not a list": {"alice": inbox() | {"unread": {}}},
            "an inbox with next_number as text": {"alice": inbox("1")},
            "an inbox with next_number true": {"alice": inbox(True)},
            "an inbox with next_number zero": {"alice": inbox(0)},
            "an inbox with a message that is a string": {"alice": inbox(unread=["Hi!"])},
            "an inbox with a message without text": {
                "alice": inbox(unread=[{"from": "bob", "sent": "2026-12-01T10:15:00"}]),
            },
            "an inbox with a sender that isn't a string": {"alice": inbox(unread=[message(42)])},
            "an inbox with a nested message": {"alice": inbox(unread=[message(extra=[1])])},
            "an inbox with a read message without a number": {
                "alice": inbox(2, read=[message()]),
            },
            "an inbox with a read number true": {"alice": inbox(2, read=[message(number=True)])},
            "an inbox with a read number zero": {"alice": inbox(2, read=[message(number=0)])},
            # A number not below next_number would be handed out again by the next read.
            "an inbox with a read number not below next_number": {
                "alice": inbox(3, read=[message(number=3)]),
            },
            "an inbox with a read number twice": {
                "alice": inbox(3, read=[message(number=1), message(number=1)]),
            },
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.write(data)
                with self.assertRaises(MessagesFileError) as caught:
                    MessageStore(self.path)
                self.assertIn("messages.json", str(caught.exception))
                if name.startswith("an inbox"):
                    self.assertIn("'alice'", str(caught.exception))  # names the bad inbox

    def test_unreadable_file_is_refused_with_a_message(self):
        os.mkdir(self.path)  # a folder where the file should be: open() fails with an OSError
        with self.assertRaises(MessagesFileError) as caught:
            MessageStore(self.path)
        self.assertIsInstance(caught.exception.__cause__, OSError)


if __name__ == "__main__":
    unittest.main()
