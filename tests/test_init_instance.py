import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from scripts.init_private_instance import initialize


class InitTests(unittest.TestCase):
    def test_private_personal_repo_is_initialized_disabled(self):
        calls=[]
        def fake(*args, input_bytes=None):
            calls.append((args, input_bytes))
            if args[:2] == ('repo','view'): return json.dumps({'isPrivate':True,'nameWithOwner':'alice/bridge','owner':{'login':'alice'}})
            if args[:2] == ('api','user'): return 'alice'
            if args[:2] in (('secret','list'),('variable','list')): return ''
            if args[:2] == ('issue','list'): return '[]'
            if args[:2] == ('issue','create'): return 'https://github.com/alice/bridge/issues/5'
            if args[:2] == ('issue','view'): return '{"number":5}'
            return ''
        with TemporaryDirectory() as tmp, patch('scripts.init_private_instance.gh',side_effect=fake):
            public=Path(tmp)/'public_key.pem'
            self.assertEqual(initialize('alice/bridge',public),'5')
            self.assertIn(b'BEGIN PUBLIC KEY',public.read_bytes())
            self.assertNotIn(b'PRIVATE KEY',public.read_bytes())
        secret_call=next(c for c in calls if c[0][:2] == ('secret','set'))
        self.assertIn(b'BEGIN PRIVATE KEY',secret_call[1])
        self.assertTrue(any(c[0][:3] == ('variable','set','BRIDGE_AUTO_ENABLED') and c[0][-1] == 'false' for c in calls))
        self.assertTrue(any(c[0][:2] == ('issue','close') for c in calls))

    def test_public_repo_fails_before_mutating(self):
        with patch('scripts.init_private_instance.gh',side_effect=[json.dumps({'isPrivate':False,'nameWithOwner':'alice/bridge','owner':{'login':'alice'}}),'alice']) as fn:
            with TemporaryDirectory() as tmp, self.assertRaises(ValueError): initialize('alice/bridge',Path(tmp)/'key')
        self.assertEqual(fn.call_count,2)

    def test_existing_secret_not_overwritten(self):
        with patch('scripts.init_private_instance.gh',side_effect=[json.dumps({'isPrivate':True,'nameWithOwner':'alice/bridge','owner':{'login':'alice'}}),'alice','BRIDGE_ENVELOPE_PRIVATE_KEY\tdate','']) as fn:
            with TemporaryDirectory() as tmp, self.assertRaises(ValueError): initialize('alice/bridge',Path(tmp)/'key')
        self.assertEqual(fn.call_count,4)

if __name__ == '__main__': unittest.main()
