"""Two-step approval protocol and quota rules; does not authenticate a human."""
import datetime as dt
import re
from bridge.send_job import OWNER_ID, REPOSITORY, TITLE

APPROVAL_PATTERN = re.compile(r'MAIL_BRIDGE_APPROVE_V1:([0-9a-f]{64})\Z')


def parse_approval(event: dict, now: dt.datetime) -> tuple[str, str]:
    if event.get('action') != 'created' or event.get('repository', {}).get('full_name') != REPOSITORY or event.get('sender', {}).get('id') != OWNER_ID:
        raise ValueError('Invalid event')
    issue, comment = event.get('issue', {}), event.get('comment', {})
    number = issue.get('number')
    if (type(number) is not int or not 1 <= number <= 999999999999 or 'pull_request' in issue or issue.get('title') != TITLE
            or issue.get('state') != 'open' or issue.get('user', {}).get('id') != OWNER_ID
            or comment.get('user', {}).get('id') != OWNER_ID):
        raise ValueError('Invalid task')
    body = comment.get('body')
    match = APPROVAL_PATTERN.fullmatch(body) if isinstance(body, str) else None
    if not match:
        raise ValueError('Invalid approval')
    try:
        created = dt.datetime.fromisoformat(comment['created_at'].replace('Z', '+00:00'))
        age = (now - created).total_seconds()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError('Invalid approval time') from None
    if age < -60 or age > 3600:
        raise ValueError('Approval expired')
    return str(number), match.group(1)


def limits(per_minute: str, per_day: str) -> tuple[int, int]:
    minute = per_minute or '10'
    day = per_day or '100'
    if not re.fullmatch(r'(?:[1-9]|10)', minute) or not re.fullmatch(r'(?:[1-9]|[1-9][0-9]|100)', day):
        raise ValueError('Invalid configured limits')
    return int(minute), int(day)


def reserve_quota(claims, now: dt.datetime, minute_limit: int, day_limit: int) -> bool:
    utc = now.astimezone(dt.timezone.utc)
    minute_period = 'minute-' + utc.strftime('%Y%m%d%H%M')
    day_period = 'day-' + utc.strftime('%Y%m%d')
    if not any(claims.reserve_slot(minute_period, slot) for slot in range(1, minute_limit + 1)):
        return False
    return any(claims.reserve_slot(day_period, slot) for slot in range(1, day_limit + 1))
