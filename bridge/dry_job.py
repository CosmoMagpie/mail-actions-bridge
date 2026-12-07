"""Run encrypted-draft pipeline against fixed synthetic input without SMTP."""
import json
import base64
import os
import re
from bridge.send_job import OWNER_ID, REPOSITORY, github_request, load_draft, validate_event
from bridge.attachments import decrypt_file

EXPECTED = {'sender': 'mock-sender@example.invalid', 'recipient': 'mock-recipient@example.invalid', 'subject': 'Synthetic mail test', 'body': 'This is a synthetic test. No email was sent.'}


def main():
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as file:
        event = json.load(file)
    if not validate_event(event, os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_REF'], os.environ['GITHUB_EVENT_NAME']):
        raise ValueError('Invalid trigger')
    number = os.environ.get('TASK_NUMBER', '')
    if not re.fullmatch(r'[1-9][0-9]{0,11}', number):
        raise ValueError('Invalid issue')
    token = os.environ['GH_TOKEN']
    issue = github_request(token, '/issues/' + number)
    draft = load_draft(issue, os.environ['ENVELOPE_PRIVATE_KEY'], EXPECTED['sender'])
    if any(getattr(draft, key) != value for key, value in EXPECTED.items()):
        raise ValueError('Non-synthetic content rejected')
    if draft.attachments:
        if len(draft.attachments) != 1 or draft.attachments[0].filename != 'synthetic.pdf':
            raise ValueError('Non-synthetic attachment rejected')
        blob = github_request(token, '/git/blobs/' + draft.attachments[0].blob_sha)
        if blob.get('encoding') != 'base64':
            raise ValueError('Invalid attachment')
        encrypted = base64.b64decode(''.join(blob['content'].split()), validate=True)
        if decrypt_file(draft.attachments[0], encrypted) != b'%PDF-1.7\nSynthetic test only\n%%EOF':
            raise ValueError('Non-synthetic attachment rejected')
    github_request(token, '/issues/' + number + '/comments', {'body': 'Encrypted synthetic draft decrypted and validated successfully. No email was sent.'})
    print('Encrypted synthetic draft validated; no email sent')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Encrypted test failed: ' + type(exc).__name__)
        raise SystemExit(1)
