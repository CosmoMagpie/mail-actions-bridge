import unittest
from dataclasses import replace
from bridge.draft import Draft


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.sender = 'owner@example.invalid'
        self.raw = {'sender': self.sender, 'recipient': 'test@example.invalid', 'subject': 'Hello', 'body': 'Body'}

    def test_digest_changes_for_every_field(self):
        original = Draft.from_untrusted(self.raw, self.sender)
        for field, value in [('sender', 'other@example.invalid'), ('recipient', 'other@example.invalid'), ('subject', 'Other'), ('body', 'Other')]:
            self.assertNotEqual(original.fingerprint(), replace(original, **{field: value}).fingerprint())

    def test_sender_must_match_configured_identity(self):
        with self.assertRaises(ValueError):
            Draft.from_untrusted(dict(self.raw, sender='other@example.invalid'), self.sender)

    def test_accepts_up_to_five_plain_recipients(self):
        value = 'a@example.invalid, b@example.invalid'
        self.assertEqual(Draft.from_untrusted(dict(self.raw, recipient=value), self.sender).recipient, value)

    def test_rejects_more_than_five_recipients_and_header_injection(self):
        too_many = ', '.join(f'user{i}@example.invalid' for i in range(6))
        for value in [too_many, 'a@example.invalid\nBcc: x@example.invalid', 'Fake <a@example.invalid>', 'a@example.invalid,', 'a@example.invalid, a@example.invalid']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                Draft.from_untrusted(dict(self.raw, recipient=value), self.sender)

    def test_rejects_unknown_fields_and_large_body(self):
        for raw in [dict(self.raw, extra='bad'), dict(self.raw, body='x' * 100_001), dict(self.raw, subject='ok\r\nBcc: x')]:
            with self.assertRaises(ValueError):
                Draft.from_untrusted(raw, self.sender)

    def test_unicode_body_is_allowed(self):
        draft = Draft.from_untrusted(dict(self.raw, subject='邮件', body='你好'), self.sender)
        self.assertEqual(draft.body, '你好')


if __name__ == '__main__':
    unittest.main()
