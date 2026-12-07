"""Hybrid-encrypted draft payloads. The encryption key stays outside the Issue."""
import base64
import binascii
import json
import os
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

CONTEXT = b'tsinghua-mail-bridge-envelope-v1'
MAX_ENVELOPE_BYTES = 200_000


def _encode(data: bytes) -> str:
    return base64.b64encode(data).decode('ascii')


def _decode(value: object, max_len: int) -> bytes:
    if not isinstance(value, str) or len(value) > max_len:
        raise ValueError('Invalid envelope')
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError('Invalid envelope') from None


def encrypt(public_pem: bytes, plaintext: bytes) -> dict:
    if not isinstance(plaintext, bytes) or len(plaintext) > 100_000:
        raise ValueError('Payload exceeds limit')
    key = serialization.load_pem_public_key(public_pem)
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 2048:
        raise ValueError('An RSA public key of at least 2048 bits is required')
    data_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    ciphertext = AESGCM(data_key).encrypt(nonce, plaintext, CONTEXT)
    wrapped = key.encrypt(data_key, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=CONTEXT))
    return {'version': 1, 'key': _encode(wrapped), 'nonce': _encode(nonce), 'ciphertext': _encode(ciphertext)}


def decrypt(private_pem: bytes, envelope: object) -> bytes:
    if not isinstance(envelope, dict) or set(envelope) != {'version', 'key', 'nonce', 'ciphertext'} or type(envelope['version']) is not int or envelope['version'] != 1:
        raise ValueError('Invalid envelope')
    if len(json.dumps(envelope)) > MAX_ENVELOPE_BYTES:
        raise ValueError('Payload exceeds limit')
    key = serialization.load_pem_private_key(private_pem, password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise ValueError('Invalid private key')
    wrapped, nonce, ciphertext = _decode(envelope['key'], 2048), _decode(envelope['nonce'], 32), _decode(envelope['ciphertext'], 150_000)
    if len(nonce) != 12 or len(ciphertext) > 100_016:
        raise ValueError('Invalid envelope')
    data_key = key.decrypt(wrapped, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=CONTEXT))
    return AESGCM(data_key).decrypt(nonce, ciphertext, CONTEXT)
