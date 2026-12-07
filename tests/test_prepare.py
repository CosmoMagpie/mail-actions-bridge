import json
import unittest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from bridge.envelope import decrypt
from bridge.prepare import prepare
from bridge.draft import Draft


class PrepareTests(unittest.TestCase):
    def test_prepare_does_not_expose_plaintext_in_envelope(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        raw = {'sender': 'owner@example.invalid', 'recipient': 'test@example.invalid', 'subject': 'Secret subject', 'body': 'Secret body'}
        result = prepare(raw, raw['sender'], public)
        self.assertNotIn('Secret body', json.dumps(result))
        self.assertEqual(json.loads(decrypt(private, result['issue_body'])), dict(raw, attachments=[]))

    def test_default_sender_is_bound_to_encrypted_draft_and_digest(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        raw = {'recipient': 'test@example.invalid', 'subject': 'Subject', 'body': 'Body'}
        result = prepare(raw, 'primary@gmail.com', public)
        decrypted = json.loads(decrypt(private, result['issue_body']))
        self.assertEqual(decrypted['sender'], 'primary@gmail.com')
        self.assertEqual(result['approved_digest'], Draft.from_untrusted(decrypted, 'primary@gmail.com').fingerprint())
        with self.assertRaises(ValueError): prepare(dict(raw, sender='secondary@gmail.com'), 'primary@gmail.com', public)

if __name__ == '__main__':
    unittest.main()
