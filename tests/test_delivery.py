import unittest
from unittest.mock import Mock
from bridge.delivery import deliver_once
from bridge.draft import Draft


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.draft = Draft.from_untrusted({'sender': 'owner@example.invalid', 'recipient': 'test@example.invalid', 'subject': 'Hello', 'body': 'Hi'}, 'owner@example.invalid')
        self.fingerprint = self.draft.fingerprint()

    def test_matching_approval_claims_then_sends(self):
        order = []
        result = deliver_once(self.draft, self.fingerprint, 'task-1', lambda t: order.append('claim') or True, lambda m: order.append('send'))
        self.assertEqual(result, 'accepted')
        self.assertEqual(order, ['claim', 'send'])

    def test_wrong_digest_never_claims_or_sends(self):
        claim, send = Mock(), Mock()
        with self.assertRaises(ValueError):
            deliver_once(self.draft, '0' * 64, 'task-1', claim, send)
        claim.assert_not_called()
        send.assert_not_called()

    def test_duplicate_claim_never_sends(self):
        send = Mock()
        self.assertEqual(deliver_once(self.draft, self.fingerprint, 'task-1', lambda _: False, send), 'already_claimed')
        send.assert_not_called()

    def test_submission_error_is_unknown_and_no_auto_retry(self):
        send = Mock(side_effect=TimeoutError())
        self.assertEqual(deliver_once(self.draft, self.fingerprint, 'task-1', lambda _: True, send), 'unknown')
        send.assert_called_once()

    def test_invalid_task_id_is_rejected(self):
        with self.assertRaises(ValueError):
            deliver_once(self.draft, self.fingerprint, '../other', Mock(), Mock())

if __name__ == '__main__':
    unittest.main()
