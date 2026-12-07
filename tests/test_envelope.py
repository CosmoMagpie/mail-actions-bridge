import base64
import copy
import unittest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from bridge.envelope import decrypt, encrypt


class EnvelopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        cls.public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)

    def test_roundtrip_and_randomness(self):
        plain = '示例邮件正文'.encode()
        one, two = encrypt(self.public, plain), encrypt(self.public, plain)
        self.assertNotEqual(one, two)
        self.assertNotIn('示例邮件正文', str(one))
        self.assertEqual(decrypt(self.private, one), plain)

    def test_tampering_fails(self):
        e = encrypt(self.public, b'test')
        data = bytearray(base64.b64decode(e['ciphertext']))
        data[0] ^= 1
        e['ciphertext'] = base64.b64encode(data).decode()
        with self.assertRaises(InvalidTag):
            decrypt(self.private, e)

    def test_unknown_fields_and_invalid_length_rejected(self):
        e = encrypt(self.public, b'test')
        with self.assertRaises(ValueError):
            decrypt(self.private, dict(e, extra='x'))
        with self.assertRaises(ValueError):
            decrypt(self.private, dict(e, nonce=base64.b64encode(b'short').decode()))

    def test_wrong_private_key_fails(self):
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        with self.assertRaises(ValueError):
            decrypt(other, encrypt(self.public, b'test'))

if __name__ == '__main__':
    unittest.main()
