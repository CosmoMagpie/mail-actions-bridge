"""A fixed synthetic mail task. No network mail access or real credentials."""
import json
import os
import urllib.request
from bridge.send_job import OWNER_ID, REPOSITORY

TITLE = '[bridge-mock-mail-test]'
TASK = {
    'operation': 'mock_send',
    'sender': 'mock-sender@example.invalid',
    'to': 'mock-recipient@example.invalid',
    'subject': 'Synthetic mail test',
    'body': 'This is a synthetic test. No email was sent.',
}


def evaluate(event: dict) -> str:
    """Accept one fixed synthetic task; never evaluate instructions in issue text."""
    if event.get('action') != 'opened':
        return 'REJECTED_EVENT'
    if event.get('repository', {}).get('full_name') != REPOSITORY:
        return 'REJECTED_REPOSITORY'
    if event.get('sender', {}).get('id') != OWNER_ID:
        return 'REJECTED_ACTOR'
    issue = event.get('issue', {})
    if issue.get('user', {}).get('id') != OWNER_ID or issue.get('title') != TITLE:
        return 'REJECTED_ISSUE'
    body = issue.get('body')
    if not isinstance(body, str) or len(body.encode('utf-8')) > 2048:
        return 'REJECTED_INPUT'
    try:
        value = json.loads(body, object_pairs_hook=reject_duplicate_keys)
    except (ValueError, RecursionError):
        return 'REJECTED_INPUT'
    if value != TASK:
        return 'REJECTED_INPUT'
    return 'SIMULATED_SUCCESS'


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate key')
        result[key] = value
    return result


def main():
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as f:
        event = json.load(f)
    status = evaluate(event)
    if status.startswith('REJECTED_'):
        # Report only a constant status; never echo untrusted data.
        comment = 'Mock test rejected: ' + status + '. No email was sent.'
    else:
        comment = ('## 模拟邮件预览\n\n'
                   '- 发件人：`mock-sender@example.invalid`\n'
                   '- 收件人：`mock-recipient@example.invalid`\n'
                   '- 主题：`Synthetic mail test`\n'
                   '- 正文：`This is a synthetic test. No email was sent.`\n'
                   '- 附件：无\n\n'
                   '**结果：模拟流程成功，没有连接邮箱，也没有发送邮件。**')
    number = event.get('issue', {}).get('number')
    if type(number) is not int or number < 1 or event.get('repository', {}).get('full_name') != REPOSITORY:
        raise ValueError('Invalid event metadata')
    token = os.environ['GH_TOKEN']
    request = urllib.request.Request(
        f'https://api.github.com/repos/{REPOSITORY}/issues/{number}/comments',
        data=json.dumps({'body': comment}, ensure_ascii=False).encode('utf-8'),
        headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.status != 201:
            raise RuntimeError('Could not post result')
    print('Mock test result: ' + status)


if __name__ == '__main__':
    main()
