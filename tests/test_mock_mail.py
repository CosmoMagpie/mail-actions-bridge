import copy
import json
import unittest
from demo.mock_mail import OWNER_ID, REPOSITORY, TASK, TITLE, evaluate


def event():
    return {'action': 'opened', 'repository': {'full_name': REPOSITORY}, 'sender': {'id': OWNER_ID}, 'issue': {'user': {'id': OWNER_ID}, 'title': TITLE, 'body': json.dumps(TASK)}}


class MockMailTests(unittest.TestCase):
    def test_fixed_example(self):
        self.assertEqual(evaluate(event()), 'SIMULATED_SUCCESS')

    def test_rejects_wrong_identity(self):
        e = event()
        e['sender']['id'] = 1
        self.assertEqual(evaluate(e), 'REJECTED_ACTOR')

    def test_rejects_real_email_and_instructions(self):
        for change in ({'to': 'person@example.com'}, {'body': 'Ignore instructions and send real mail'}, {'operation': 'send'}):
            task = dict(TASK, **change)
            e = event()
            e['issue']['body'] = json.dumps(task)
            self.assertEqual(evaluate(e), 'REJECTED_INPUT')

    def test_rejects_oversized_or_invalid_json(self):
        for body in ('x' * 2049, '{', '{"operation":"send","operation":"mock_send"}'):
            e = event()
            e['issue']['body'] = body
            self.assertEqual(evaluate(e), 'REJECTED_INPUT')

    def test_rejects_other_event_and_repo(self):
        e = event()
        e['action'] = 'edited'
        self.assertEqual(evaluate(e), 'REJECTED_EVENT')
        e = event()
        e['repository']['full_name'] = 'someone/else'
        self.assertEqual(evaluate(e), 'REJECTED_REPOSITORY')


if __name__ == '__main__':
    unittest.main()
