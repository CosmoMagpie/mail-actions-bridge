import base64
import hashlib
import unittest
from dataclasses import replace
from unittest.mock import Mock
from cryptography.exceptions import InvalidTag
from bridge.attachments import decrypt_file, encrypt_file
from bridge.delivery import deliver_once
from bridge.draft import Draft


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        self.data = b'%PDF-1.7\nsynthetic PDF bytes'
        self.encrypted, key, nonce = encrypt_file(self.data)
        self.sender = 'owner@example.invalid'
        self.raw = {'sender': self.sender, 'recipient': 'recipient@example.invalid', 'subject': 'Test', 'body': 'Test', 'attachments': [{'filename': 'resume.pdf', 'content_type': 'application/pdf', 'size': len(self.data), 'sha256': hashlib.sha256(self.data).hexdigest(), 'blob_sha': 'a' * 40, 'key': key, 'nonce': nonce}]}
        self.draft = Draft.from_untrusted(self.raw, self.sender)

    def test_encrypted_roundtrip_and_mime(self):
        attachment = self.draft.attachments[0]
        self.assertNotIn(self.data, self.encrypted)
        self.assertEqual(decrypt_file(attachment, self.encrypted), self.data)
        send = Mock()
        self.assertEqual(deliver_once(self.draft, self.draft.fingerprint(), 'task', lambda _: True, send, lambda a: decrypt_file(a, self.encrypted)), 'accepted')
        message = send.call_args.args[0]
        item = next(message.iter_attachments())
        self.assertEqual(item.get_filename(), 'resume.pdf')
        self.assertEqual(item.get_payload(decode=True), self.data)

    def test_non_pdf_attachment_is_encrypted_and_sent(self):
        data = b'\x89PNG\r\n\x1a\nsynthetic image'
        encrypted, key, nonce = encrypt_file(data)
        attachment = dict(self.raw['attachments'][0], filename='photo.png', content_type='image/png', size=len(data), sha256=hashlib.sha256(data).hexdigest(), key=key, nonce=nonce)
        draft = Draft.from_untrusted(dict(self.raw, attachments=[attachment]), self.sender)
        send = Mock()
        self.assertEqual(deliver_once(draft, draft.fingerprint(), 'task', lambda _: True, send, lambda a: decrypt_file(a, encrypted)), 'accepted')
        item = next(send.call_args.args[0].iter_attachments())
        self.assertEqual((item.get_content_type(), item.get_filename(), item.get_payload(decode=True)), ('image/png', 'photo.png', data))

    def test_tamper_fails_before_claim(self):
        claim = Mock()
        encrypted = bytearray(self.encrypted)
        encrypted[0] ^= 1
        with self.assertRaises(InvalidTag):
            deliver_once(self.draft, self.draft.fingerprint(), 'task', claim, Mock(), lambda a: decrypt_file(a, bytes(encrypted)))
        claim.assert_not_called()

    def test_invalid_filename_and_mime_rejected(self):
        for changed in ({'filename': '../secret.pdf'}, {'content_type': 'text/html; charset=utf-8'}, {'content_type': 'pdf'}, {'size': 25 * 1024 * 1024 + 1}):
            attachment = dict(self.raw['attachments'][0], **changed)
            with self.assertRaises(ValueError):
                Draft.from_untrusted(dict(self.raw, attachments=[attachment]), self.sender)

    def test_attachment_included_in_fingerprint(self):
        no_attachment = replace(self.draft, attachments=())
        self.assertNotEqual(no_attachment.fingerprint(), self.draft.fingerprint())

if __name__ == '__main__':
    unittest.main()
