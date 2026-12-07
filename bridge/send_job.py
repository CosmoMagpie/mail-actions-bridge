"""Manual, one-draft GitHub Actions sender. Never print message or secrets."""
import hmac
import base64
import json
import os
import re
import smtplib
import ssl
import sys
import urllib.request
from bridge.claims import GitHubClaims
from bridge.attachments import decrypt_file
from bridge.accounts import configured_accounts, resolve_sender
from bridge.delivery import deliver_once
from bridge.draft import Draft
from bridge.envelope import decrypt

REPOSITORY = os.environ.get('GITHUB_REPOSITORY') or 'example-owner/example-repository'
OWNER_ID = int(os.environ.get('GITHUB_REPOSITORY_OWNER_ID') or '0')
TITLE = '[encrypted-mail-draft]'
CONTROL_NUMBER = int(os.environ.get('BRIDGE_CONTROL_ISSUE') or '0')
CONTROL_TITLE = '[mail-bridge-control]'


def unique_json(text):
    def pairs(items):
        output = {}
        for k, value in items:
            if k in output:
                raise ValueError('Duplicate field')
            output[k] = value
        return output
    return json.loads(text, object_pairs_hook=pairs)


def github_request(token, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode('utf-8')
    req = urllib.request.Request('https://api.github.com/repos/' + REPOSITORY + path, data=data,
        headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.load(response)


def control_enabled(token, fetch=None):
    if CONTROL_NUMBER < 1:
        return False
    fetch = fetch or github_request
    issue = fetch(token, '/issues/' + str(CONTROL_NUMBER))
    return (issue.get('number') == CONTROL_NUMBER and issue.get('title') == CONTROL_TITLE
            and issue.get('state') == 'open' and issue.get('user', {}).get('id') == OWNER_ID)


def validate_event(event, repo, ref, event_name):
    return (repo == REPOSITORY and ref == 'refs/heads/main' and event_name == 'workflow_dispatch'
            and event.get('sender', {}).get('id') == OWNER_ID
            and event.get('repository', {}).get('full_name') == REPOSITORY)


def load_payload(issue, private_key):
    if (issue.get('title') != TITLE or issue.get('state') != 'open'
            or issue.get('user', {}).get('id') != OWNER_ID):
        raise ValueError('Invalid task')
    raw = issue.get('body')
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > 200_000:
        raise ValueError('Invalid task')
    plaintext = decrypt(private_key.encode('utf-8'), unique_json(raw))
    return unique_json(plaintext.decode('utf-8'))


def load_draft(issue, private_key, configured_user):
    return Draft.from_untrusted(load_payload(issue, private_key), configured_user)


def load_account_draft(issue, private_key, accounts, default_sender=None):
    raw = load_payload(issue, private_key)
    account = resolve_sender(raw, accounts, default_sender)
    if 'sender' not in raw:
        raw = dict(raw, sender=account.address)
    return Draft.from_untrusted(raw, account.address), account


def main():
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as file:
        event = json.load(file)
    if not validate_event(event, os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_REF'], os.environ['GITHUB_EVENT_NAME']):
        raise ValueError('Invalid trigger')
    issue_number = os.environ.get('TASK_NUMBER', '')
    approval = os.environ.get('APPROVED_DIGEST', '')
    if not re.fullmatch(r'[1-9][0-9]{0,11}', issue_number) or not re.fullmatch(r'[0-9a-f]{64}', approval):
        raise ValueError('Invalid approval')
    token, private_key = (os.environ.get(name, '') for name in ('GH_TOKEN', 'ENVELOPE_PRIVATE_KEY'))
    if not all((token, private_key)):
        raise RuntimeError('Missing configuration')
    accounts = configured_accounts(os.environ)
    if not control_enabled(token):
        raise RuntimeError('Mail bridge disabled')
    issue = github_request(token, '/issues/' + issue_number)
    draft, account = load_account_draft(issue, private_key, accounts, os.environ.get('GMAIL_PRIMARY_USER'))
    if not hmac.compare_digest(draft.fingerprint(), approval):
        raise ValueError('Approval mismatch')
    claim = GitHubClaims(REPOSITORY, token, os.environ['GITHUB_SHA'])

    def smtp_send(message):
        if not control_enabled(token):
            raise RuntimeError('Mail bridge disabled')
        with smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, context=ssl.create_default_context(), timeout=30) as smtp:
            smtp.login(account.address, account.password)
            if not control_enabled(token):
                raise RuntimeError('Mail bridge disabled')
            refused = smtp.send_message(message)
            if refused:
                raise RuntimeError('Recipient rejected')

    def load_attachment(info):
        blob = github_request(token, '/git/blobs/' + info.blob_sha)
        if blob.get('encoding') != 'base64' or not isinstance(blob.get('content'), str):
            raise ValueError('Invalid encrypted attachment')
        encrypted = base64.b64decode(''.join(blob['content'].split()), validate=True)
        return decrypt_file(info, encrypted)

    task_id = 'issue-' + issue_number + '-' + approval[:16]
    status = deliver_once(draft, approval, task_id, claim.claim, smtp_send, load_attachment)
    print('Delivery status: ' + status)
    comments = {'accepted': 'SMTP server accepted the message.',
                'already_claimed': 'This task was already attempted; no new email was sent.',
                'unknown': 'Delivery status is uncertain. Check your mailbox before any retry.'}
    github_request(token, '/issues/' + issue_number + '/comments', {'body': comments[status]})


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Delivery check failed: ' + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
