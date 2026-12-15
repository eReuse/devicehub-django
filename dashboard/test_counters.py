from django.test import SimpleTestCase

from dashboard.counters import parse_payload


class ParsePayloadTests(SimpleTestCase):

    def test_topic_and_institution(self):
        self.assertEqual(parse_payload("inbox:17"), ("inbox", 17))

    def test_topic_may_contain_colons(self):
        self.assertEqual(parse_payload("state:group:17"), ("state:group", 17))

    def test_malformed(self):
        for payload in ("", "inbox", "inbox:", ":17", "inbox:x", "inbox:-1"):
            self.assertIsNone(parse_payload(payload), payload)
