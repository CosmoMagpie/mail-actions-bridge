"""Read a draft from stdin; output only encrypted Issue payload and digest."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
from bridge.draft import Draft
from bridge.envelope import encrypt
from bridge.send_job import unique_json


def prepare(raw: object, expected_sender: str, public_pem: bytes) -> dict:
    if isinstance(raw, dict) and 'sender' not in raw:
        raw = dict(raw, sender=expected_sender)
    draft = Draft.from_untrusted(raw, expected_sender)
    payload = json.dumps(asdict(draft), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return {'approved_digest': draft.fingerprint(), 'issue_body': encrypt(public_pem, payload)}


def main():
    if len(sys.argv) > 2:
        raise ValueError('Supply at most one sender argument')
    sender = sys.argv[1] if len(sys.argv) == 2 else os.environ.get('GMAIL_PRIMARY_USER', '')
    if not sender:
        raise ValueError('Default primary Gmail address must be provided')
    data = sys.stdin.read(110_000)
    if sys.stdin.read(1):
        raise ValueError('Draft too large')
    result = prepare(unique_json(data), sender, Path('public_key.pem').read_bytes())
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Could not prepare draft: ' + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
