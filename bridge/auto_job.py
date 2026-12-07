"""Process a connector approval. GitHub identity cannot prove a human approved."""
import base64
import datetime as dt
import hmac
import json
import os
import smtplib
import ssl
import sys
from bridge.attachments import decrypt_file
from bridge.accounts import UnconfiguredSender, configured_accounts
from bridge.auto_policy import limits, parse_approval, reserve_quota
from bridge.claims import GitHubClaims
from bridge.delivery import deliver_once
from bridge.send_job import OWNER_ID, REPOSITORY, control_enabled, github_request, load_account_draft


def enabled(token):
    if os.environ.get('BRIDGE_AUTO_ENABLED') != 'true':
        return False
    return control_enabled(token, fetch=github_request)


def report(token, issue_number, message):
    github_request(token, '/issues/' + issue_number + '/comments', {'body': message})


def main():
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as file:
        event = json.load(file)
    if os.environ.get('GITHUB_EVENT_NAME') != 'issue_comment' or os.environ.get('GITHUB_REPOSITORY') != REPOSITORY or os.environ.get('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('Invalid context')
    number, approval = parse_approval(event, dt.datetime.now(dt.timezone.utc))
    token = os.environ.get('GH_TOKEN', '')
    if not token:
        raise ValueError('Missing token')
    if not enabled(token):
        report(token, number, '自动发信已停用；没有发送邮件。')
        return
    try:
        private_key = os.environ.get('ENVELOPE_PRIVATE_KEY', '')
        if not private_key:
            raise ValueError('Missing configuration')
        accounts = configured_accounts(os.environ)
        comment_id = event['comment'].get('id')
        if type(comment_id) is not int or comment_id <= 0:
            raise ValueError('Invalid comment')
        current_comment = github_request(token, '/issues/comments/' + str(comment_id))
        if (current_comment.get('body') != event['comment']['body'] or current_comment.get('user', {}).get('id') != OWNER_ID
                or current_comment.get('updated_at') != current_comment.get('created_at')):
            raise ValueError('Approval changed')
        issue = github_request(token, '/issues/' + number)
        draft, account = load_account_draft(issue, private_key, accounts, os.environ.get('GMAIL_PRIMARY_USER'))
        if not hmac.compare_digest(draft.fingerprint(), approval):
            report(token, number, '草稿与确认内容不一致；没有发送邮件。')
            return
        minute, day = limits(os.environ.get('BRIDGE_PER_MINUTE', ''), os.environ.get('BRIDGE_PER_DAY', ''))
        claims = GitHubClaims(REPOSITORY, token, os.environ['GITHUB_SHA'])
    except UnconfiguredSender:
        try:
            report(token, number, '发件账号未配置；没有发送邮件。请确认选用已配置的邮箱，并重新准备本次草稿。')
        except Exception:
            pass
        raise
    except Exception:
        try:
            report(token, number, '任务校验失败；没有发送邮件。请检查草稿、确认内容或桥梁配置。')
        except Exception:
            pass
        raise

    def claim(task):
        if not enabled(token):
            raise RuntimeError('Disabled')
        if not claims.claim(task):
            return False
        if not reserve_quota(claims, dt.datetime.now(dt.timezone.utc), minute, day):
            raise RuntimeError('Quota exceeded')
        if not enabled(token):
            raise RuntimeError('Disabled')
        return True

    def load_attachment(info):
        blob = github_request(token, '/git/blobs/' + info.blob_sha)
        if blob.get('encoding') != 'base64' or not isinstance(blob.get('content'), str):
            raise ValueError('Invalid encrypted attachment')
        return decrypt_file(info, base64.b64decode(''.join(blob['content'].split()), validate=True))

    def smtp_send(message):
        if not enabled(token):
            raise RuntimeError('Disabled')
        with smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, context=ssl.create_default_context(), timeout=30) as smtp:
            smtp.login(account.address, account.password)
            if not enabled(token):
                raise RuntimeError('Disabled')
            if smtp.send_message(message):
                raise RuntimeError('Recipient rejected')

    try:
        status = deliver_once(draft, approval, 'comment-' + str(comment_id), claim, smtp_send, load_attachment)
    except Exception:
        report(token, number, '任务未能开始发送，可能是限额、停用或校验未通过；请检查工作流。')
        raise
    messages = {'accepted': '发件账号的 SMTP 服务器已接受邮件。', 'already_claimed': '该任务已处理或尝试过；本次没有再次发送。', 'unknown': '发送结果不确定，请先检查邮箱，不要直接重试。'}
    report(token, number, messages[status])
    print('Automatic delivery status: ' + status)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Automatic task failed: ' + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
