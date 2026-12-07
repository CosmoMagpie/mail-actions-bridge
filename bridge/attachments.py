"""Authenticated encryption for one attachment of any file type."""
import base64
import hashlib
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

CONTEXT = b'tsinghua-mail-bridge-attachment-v1'
MAX_SIZE = 25 * 1024 * 1024


def encrypt_file(data: bytes):
    if not isinstance(data, bytes) or not data or len(data) > MAX_SIZE:
        raise ValueError('Only a non-empty file up to 25 MiB is supported')
    key, nonce = AESGCM.generate_key(bit_length=256), os.urandom(12)
    encrypted = AESGCM(key).encrypt(nonce, data, CONTEXT)
    return encrypted, base64.b64encode(key).decode('ascii'), base64.b64encode(nonce).decode('ascii')


def decrypt_file(info, encrypted):
    key, nonce = base64.b64decode(info.key, validate=True), base64.b64decode(info.nonce, validate=True)
    if len(encrypted) != info.size + 16:
        raise ValueError('Incorrect attachment size')
    data = AESGCM(key).decrypt(nonce, encrypted, CONTEXT)
    if len(data) != info.size or hashlib.sha256(data).hexdigest() != info.sha256:
        raise ValueError('Incorrect attachment content')
    return data
