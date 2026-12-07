"""Atomic GitHub ref claims shared by workflow runs."""
import json
import os
import re
import urllib.error
import urllib.request

TASK_ID = r'(?:issue-[1-9][0-9]{0,11}(?:-[0-9a-f]{16})?|comment-[1-9][0-9]{0,11})'
CLAIM_PATH = r'(?:bridge-claimed/' + TASK_ID + r'|bridge-quota/(?:day-[0-9]{8}|minute-[0-9]{12})/slot-[0-9]{2,3})'


class GitHubClaims:
    def __init__(self, repo: str, token: str, sha: str):
        if (not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo)
                or repo != (os.environ.get('GITHUB_REPOSITORY') or repo)
                or not re.fullmatch('[0-9a-f]{40}', sha)):
            raise ValueError('Invalid repository context')
        self.repo, self.token, self.sha = repo, token, sha

    def _request(self, method: str, path: str, body=None):
        data = None if body is None else json.dumps(body).encode('utf-8')
        req = urllib.request.Request('https://api.github.com/repos/' + self.repo + path, data=data, method=method,
            headers={'Authorization': 'Bearer ' + self.token, 'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json'})
        return urllib.request.urlopen(req, timeout=15)

    def _create_once(self, path: str) -> bool:
        if not re.fullmatch(CLAIM_PATH, path):
            raise ValueError('Invalid claim path')
        ref = 'refs/heads/' + path
        try:
            with self._request('POST', '/git/refs', {'ref': ref, 'sha': self.sha}) as response:
                if response.status != 201:
                    raise RuntimeError('Claim failed')
                return True
        except urllib.error.HTTPError as exc:
            if exc.code != 422:
                raise RuntimeError('Claim failed') from None
            try:
                with self._request('GET', '/git/ref/heads/' + path) as response:
                    existing = json.load(response)
                    if existing.get('ref') == ref:
                        return False
            except Exception:
                pass
            raise RuntimeError('Claim failed') from None

    def claim(self, task_id: str) -> bool:
        if not isinstance(task_id, str) or not re.fullmatch(TASK_ID, task_id):
            raise ValueError('Invalid task id')
        return self._create_once('bridge-claimed/' + task_id)

    def reserve_slot(self, period: str, slot: int) -> bool:
        if not isinstance(period, str) or not re.fullmatch(r'(day-[0-9]{8}|minute-[0-9]{12})', period) or type(slot) is not int or not 1 <= slot <= 100:
            raise ValueError('Invalid quota slot')
        return self._create_once(f'bridge-quota/{period}/slot-{slot:02d}')
