"""Validate a draft with up to five plain recipients and one attachment.

This module is not a sender or an approval mechanism. The caller must obtain the
expected sender from trusted configuration, not from email or Issue contents.
"""
from dataclasses import asdict, dataclass
import base64
import binascii
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.utils import getaddresses
import hashlib
import json
import re

MAX_RECIPIENTS = 5
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
MIME_TYPE = re.compile(r'[a-z0-9][a-z0-9.+_-]{0,63}/[a-z0-9][a-z0-9.+_-]{0,63}')


def _address(value: str) -> str:
    if not isinstance(value, str) or len(value) > 254 or not value.isascii() or any(x in value for x in '\r\n\x00'):
        raise ValueError('Invalid email address')
    try:
        parsed = Address(addr_spec=value)
    except (ValueError, IndexError, HeaderParseError):
        raise ValueError('Invalid email address') from None
    if not parsed.username or not parsed.domain or parsed.addr_spec != value:
        raise ValueError('Use a single plain email address')
    return parsed.addr_spec


def _recipients(value: str) -> str:
    if not isinstance(value, str) or not value.isascii() or any(c in value for c in '\r\n\x00') or len(value) > 1000:
        raise ValueError('Invalid recipient list')
    parsed = getaddresses([value])
    if not 1 <= len(parsed) <= MAX_RECIPIENTS:
        raise ValueError('Use 1 to 5 plain email addresses')
    addresses = []
    for name, address in parsed:
        if name or not address:
            raise ValueError('Use plain email addresses without display names')
        addresses.append(_address(address))
    if len({a.casefold() for a in addresses}) != len(addresses):
        raise ValueError('Duplicate recipient')
    return value


@dataclass(frozen=True)
class Attachment:
    filename: str
    content_type: str
    size: int
    sha256: str
    blob_sha: str
    key: str
    nonce: str

    @classmethod
    def from_untrusted(cls, raw):
        fields = {'filename', 'content_type', 'size', 'sha256', 'blob_sha', 'key', 'nonce'}
        if not isinstance(raw, dict) or set(raw) != fields:
            raise ValueError('Invalid attachment')
        name = raw['filename']
        if not isinstance(name, str) or not name or len(name) > 150 or any(c in name for c in '\r\n\x00/\\'):
            raise ValueError('Invalid attachment filename')
        content_type = raw['content_type']
        if not isinstance(content_type, str) or not MIME_TYPE.fullmatch(content_type) or content_type.split('/')[0] in ('multipart', 'message') or type(raw['size']) is not int or not 1 <= raw['size'] <= MAX_ATTACHMENT_BYTES:
            raise ValueError('Invalid attachment type or size')
        if not isinstance(raw['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', raw['sha256']) or not isinstance(raw['blob_sha'], str) or not re.fullmatch('[0-9a-f]{40}', raw['blob_sha']):
            raise ValueError('Invalid attachment hash')
        try:
            key = base64.b64decode(raw['key'], validate=True)
            nonce = base64.b64decode(raw['nonce'], validate=True)
        except (binascii.Error, ValueError, TypeError):
            raise ValueError('Invalid attachment encryption') from None
        if len(key) != 32 or len(nonce) != 12:
            raise ValueError('Invalid attachment encryption')
        return cls(**raw)


@dataclass(frozen=True)
class Draft:
    sender: str
    recipient: str
    subject: str
    body: str
    attachments: tuple[Attachment, ...] = ()

    @classmethod
    def from_untrusted(cls, raw: object, expected_sender: str) -> 'Draft':
        if not isinstance(raw, dict) or set(raw) not in ({'sender', 'recipient', 'subject', 'body'}, {'sender', 'recipient', 'subject', 'body', 'attachments'}):
            raise ValueError('Unexpected draft fields')
        sender = _address(raw['sender'])
        if sender.casefold() != _address(expected_sender).casefold():
            raise ValueError('Sender does not match configured account')
        recipient = _recipients(raw['recipient'])
        subject, body = raw['subject'], raw['body']
        if not isinstance(subject, str) or not subject.strip() or len(subject) > 200 or any(c in subject for c in '\r\n\x00'):
            raise ValueError('Invalid subject')
        if not isinstance(body, str) or not body.strip() or len(body.encode('utf-8')) > 100_000 or '\x00' in body:
            raise ValueError('Invalid body')
        attachment_data = raw.get('attachments', [])
        if not isinstance(attachment_data, list) or len(attachment_data) > 1:
            raise ValueError('At most one attachment is supported')
        return cls(sender, recipient, subject, body, tuple(Attachment.from_untrusted(a) for a in attachment_data))

    def fingerprint(self) -> str:
        canonical = json.dumps(asdict(self), ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
        return hashlib.sha256(canonical).hexdigest()
