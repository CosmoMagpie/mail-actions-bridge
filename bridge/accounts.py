"""Trusted sender identities and SMTP endpoints. No server choice from drafts."""
from dataclasses import dataclass, field
from bridge.draft import _address


class UnconfiguredSender(ValueError):
    """The requested sender does not match any configured mail account."""


@dataclass(frozen=True)
class Account:
    address: str
    password: str = field(repr=False)
    smtp_host: str = ''
    smtp_port: int = 465


def configured_accounts(env):
    accounts = {}
    for username_key, password_key, host in (
        ('MAIL_USER', 'MAIL_PASSWORD', 'mails.tsinghua.edu.cn'),
        ('QQ_MAIL_USER', 'QQ_MAIL_PASSWORD', 'smtp.qq.com'),
        ('GMAIL_PRIMARY_USER', 'GMAIL_PRIMARY_PASSWORD', 'smtp.gmail.com'),
        ('GMAIL_SECONDARY_USER', 'GMAIL_SECONDARY_PASSWORD', 'smtp.gmail.com'),
    ):
        user, password = env.get(username_key, ''), env.get(password_key, '')
        if not user and not password:
            continue
        if not user or not password:
            continue
        address = _address(user)
        key = address.casefold()
        if key in accounts:
            raise ValueError('Duplicate account identity')
        accounts[key] = Account(address, password, host)
    if not accounts:
        raise ValueError('No configured accounts')
    return accounts


def resolve_sender(raw, accounts, default_sender=None):
    if not isinstance(raw, dict):
        raise ValueError('Invalid sender')
    sender = raw['sender'] if 'sender' in raw else default_sender
    if not isinstance(sender, str):
        raise UnconfiguredSender('Default sender is not configured')
    address = _address(sender)
    account = accounts.get(address.casefold())
    if account is None:
        raise UnconfiguredSender('Sender is not configured')
    return account
