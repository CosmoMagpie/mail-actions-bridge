"""Initialize a NEW personal private repo. Never prints or persists private keys locally."""
import argparse
import json
from pathlib import Path
import re
import subprocess
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def gh(*args, input_bytes=None):
    result = subprocess.run(['gh', *args], input=input_bytes, capture_output=True)
    if result.returncode:
        raise RuntimeError('GitHub CLI operation failed: ' + ' '.join(args[:2]))
    return result.stdout.decode('utf-8').strip()


def initialize(repo, public_path):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ValueError('Invalid repository name')
    info = json.loads(gh('repo', 'view', repo, '--json', 'nameWithOwner,isPrivate,owner'))
    login = gh('api', 'user', '--jq', '.login')
    if (not info.get('isPrivate') or info['nameWithOwner'].casefold() != repo.casefold()
            or info['owner']['login'].casefold() != login.casefold()):
        raise ValueError('A private personal repository owned by the authenticated user is required')
    secrets = gh('secret', 'list', '--repo', repo)
    variables = gh('variable', 'list', '--repo', repo)
    if any(line.split()[0] == 'BRIDGE_ENVELOPE_PRIVATE_KEY' for line in secrets.splitlines() if line.split()):
        raise ValueError('Encryption secret already exists; refusing to replace it')
    if any(line.split()[0] in {'BRIDGE_CONTROL_ISSUE', 'BRIDGE_AUTO_ENABLED'} for line in variables.splitlines() if line.split()):
        raise ValueError('Existing bridge configuration found; refusing to overwrite it')
    existing = json.loads(gh('issue', 'list', '--repo', repo, '--state', 'all', '--search', '[mail-bridge-control] in:title', '--json', 'title,number', '--limit', '100'))
    if any(item['title'] == '[mail-bridge-control]' for item in existing):
        raise ValueError('Existing bridge control issue found; inspect it manually')
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    gh('secret', 'set', 'BRIDGE_ENVELOPE_PRIVATE_KEY', '--repo', repo, input_bytes=private)
    public_path.write_bytes(public)
    issue_url = gh('issue', 'create', '--repo', repo, '--title', '[mail-bridge-control]', '--body', 'Close this issue to stop all bridge mail; open it to permit separately enabled workflows.')
    issue = json.loads(gh('issue', 'view', issue_url, '--repo', repo, '--json', 'number'))
    number = str(issue['number'])
    if not re.fullmatch('[1-9][0-9]*', number):
        raise ValueError('Invalid created issue number')
    gh('issue', 'close', number, '--repo', repo)
    gh('variable', 'set', 'BRIDGE_CONTROL_ISSUE', '--repo', repo, '--body', number)
    gh('variable', 'set', 'BRIDGE_AUTO_ENABLED', '--repo', repo, '--body', 'false')
    return number


def main():
    parser = argparse.ArgumentParser(description='Initialize a NEW private personal bridge. Automatic and manual sending start disabled.')
    parser.add_argument('--repo', required=True, help='Owner/repository, existing private personal repository')
    args = parser.parse_args()
    path = Path(__file__).resolve().parent.parent / 'public_key.pem'
    issue = initialize(args.repo, path)
    print('Initialized control issue #' + issue + '; sending is disabled. Commit the new public_key.pem to this repository.')
    print('Set account secrets manually, test without sending, then explicitly enable the desired mode.')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Initialization stopped: ' + str(exc))
        raise SystemExit(1)
