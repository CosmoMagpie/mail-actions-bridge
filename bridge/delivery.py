"""One-shot delivery coordinator; caller supplies durable atomic claims and SMTP."""
import hashlib
import hmac
import re
from email.message import EmailMessage
from bridge.draft import Draft


def deliver_once(draft: Draft, approved_fingerprint: str, task_id: str, claim, send, attachment_loader=None) -> str:
    """Claim a task before submission. Ambiguous failures must never be retried automatically.

    `claim(task_id)` MUST be a durable, atomic create-if-absent shared by all
    workers. `send(message)` returns only after the server accepts it.
    This helper is not an authentication or user-approval system.
    """
    if not isinstance(task_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', task_id):
        raise ValueError('Invalid task id')
    if not isinstance(approved_fingerprint, str) or not re.fullmatch(r'[0-9a-f]{64}', approved_fingerprint):
        raise ValueError('Invalid approval digest')
    if not hmac.compare_digest(draft.fingerprint(), approved_fingerprint):
        raise ValueError('Draft differs from approved content')
    msg = EmailMessage()
    msg['From'] = draft.sender
    msg['To'] = draft.recipient
    msg['Subject'] = draft.subject
    msg['Message-ID'] = '<bridge-' + hashlib.sha256(task_id.encode()).hexdigest() + '@' + draft.sender.split('@', 1)[1] + '>'
    msg.set_content(draft.body)
    for attachment in draft.attachments:
        if attachment_loader is None:
            raise ValueError('Attachment loader required')
        data = attachment_loader(attachment)
        if len(data) != attachment.size or hashlib.sha256(data).hexdigest() != attachment.sha256:
            raise ValueError('Invalid attachment')
        maintype, subtype = attachment.content_type.split('/', 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=attachment.filename)
    if not claim(task_id):
        return 'already_claimed'
    try:
        send(msg)
    except Exception:
        # Do not expose an SMTP error (it may contain private data), nor retry.
        return 'unknown'
    return 'accepted'
