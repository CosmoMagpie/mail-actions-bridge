import io
import json
import unittest
import urllib.error
from unittest.mock import Mock, patch
from bridge.claims import GitHubClaims
from bridge.send_job import REPOSITORY


class Response(io.BytesIO):
    status = 201


class ClaimsTests(unittest.TestCase):
    def setUp(self):
        self.claims = GitHubClaims(REPOSITORY, 'fake', 'a' * 40)

    def test_atomic_creation(self):
        with patch.object(self.claims, '_request', return_value=Response(b'{}')) as request:
            self.assertTrue(self.claims.claim('issue-123'))
            self.assertEqual(request.call_args.args[2]['ref'], 'refs/heads/bridge-claimed/issue-123')

    def test_approval_comment_and_digest_claims_are_distinct(self):
        with patch.object(self.claims, '_request', side_effect=lambda *args: Response(b'{}')) as request:
            self.assertTrue(self.claims.claim('comment-456'))
            self.assertEqual(request.call_args.args[2]['ref'], 'refs/heads/bridge-claimed/comment-456')
            self.assertTrue(self.claims.claim('issue-12-' + 'a' * 16))
            self.assertEqual(request.call_args.args[2]['ref'], 'refs/heads/bridge-claimed/issue-12-' + 'a' * 16)

    def test_existing_ref_rejects_repeat(self):
        error = urllib.error.HTTPError('x', 422, 'x', {}, None)
        existing = Response(json.dumps({'ref': 'refs/heads/bridge-claimed/issue-123'}).encode())
        with patch.object(self.claims, '_request', side_effect=[error, existing]):
            self.assertFalse(self.claims.claim('issue-123'))

    def test_error_is_not_mistaken_for_duplicate(self):
        error = urllib.error.HTTPError('x', 422, 'x', {}, None)
        with patch.object(self.claims, '_request', side_effect=[error, OSError()]):
            with self.assertRaises(RuntimeError):
                self.claims.claim('issue-123')

    def test_bad_identifier_never_calls_github(self):
        with patch.object(self.claims, '_request') as request:
            for value in ('../other', 'issue-0', 'comment-', 'issue-1-xyz'):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    self.claims.claim(value)
            request.assert_not_called()

    def test_quota_ref_and_invalid_slots(self):
        with patch.object(self.claims, '_request', side_effect=lambda *args: Response(b'{}')) as request:
            self.assertTrue(self.claims.reserve_slot('day-20261206', 3))
            self.assertEqual(request.call_args.args[2]['ref'], 'refs/heads/bridge-quota/day-20261206/slot-03')
            self.assertTrue(self.claims.reserve_slot('day-20261206', 100))
            self.assertEqual(request.call_args.args[2]['ref'], 'refs/heads/bridge-quota/day-20261206/slot-100')
            with self.assertRaises(ValueError): self.claims.reserve_slot('day-20261206', 101)
            with self.assertRaises(ValueError): self.claims.reserve_slot('../bad', 1)

if __name__ == '__main__':
    unittest.main()
