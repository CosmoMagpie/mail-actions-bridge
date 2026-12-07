import datetime as dt
import json
import os
import threading
import unittest
from unittest.mock import Mock, mock_open, patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from bridge.auto_job import main
from bridge.auto_policy import limits, parse_approval, reserve_quota
from bridge.draft import Draft
from bridge.envelope import encrypt
from bridge.send_job import OWNER_ID, REPOSITORY, TITLE


class FakeClaims:
    def __init__(self):
        self.keys = set()
        self.lock = threading.Lock()
    def reserve_slot(self, period, slot):
        with self.lock:
            key = (period, slot)
            if key in self.keys:
                return False
            self.keys.add(key)
            return True


class AutoTests(unittest.TestCase):
    def setUp(self):
        # The module default is 0 (disabled) outside Actions; tests opt into a control issue.
        patch('bridge.send_job.CONTROL_NUMBER', 10).start()
        self.addCleanup(patch.stopall)

    @classmethod
    def setUpClass(cls):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        cls.raw = {'sender':'owner@example.invalid','recipient':'recipient@example.invalid','subject':'test','body':'body'}
        cls.draft = Draft.from_untrusted(cls.raw, cls.raw['sender'])
        cls.issue = {'number': 11, 'title':TITLE,'state':'open','user':{'id':OWNER_ID},'body':json.dumps(encrypt(public,json.dumps(cls.raw).encode()))}

    def event(self):
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        return {'action':'created','repository':{'full_name':REPOSITORY},'sender':{'id':OWNER_ID},'issue':self.issue,'comment':{'id':123, 'user':{'id':OWNER_ID},'body':'MAIL_BRIDGE_APPROVE_V1:'+self.draft.fingerprint(),'created_at':now}}

    def test_requires_comment_correct_actor_and_issue(self):
        now=dt.datetime.now(dt.timezone.utc)
        e=self.event()
        self.assertEqual(parse_approval(e, now)[0], '11')
        for modify in ('actor','comment_actor','title','body','action','pr'):
            e=self.event()
            e['issue'] = dict(e['issue'])
            if modify == 'actor': e['sender']={'id':1}
            if modify == 'comment_actor': e['comment']['user']={'id':1}
            if modify == 'title': e['issue']['title']='other'
            if modify == 'body': e['comment']['body']='send now'
            if modify == 'action': e['action']='edited'
            if modify == 'pr': e['issue']['pull_request']={}
            with self.subTest(modify=modify), self.assertRaises(ValueError): parse_approval(e, now)

    def test_approval_expires_after_one_hour(self):
        e=self.event()
        e['comment']['created_at']=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(minutes=61)).isoformat()
        with self.assertRaises(ValueError): parse_approval(e,dt.datetime.now(dt.timezone.utc))
        e=self.event()
        e['comment']['created_at']=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(minutes=59)).isoformat()
        self.assertEqual(parse_approval(e,dt.datetime.now(dt.timezone.utc))[0], '11')

    def test_limits_and_atomic_quota(self):
        self.assertEqual(limits('', ''),(10,100))
        self.assertEqual(limits('1', '50'), (1, 50))
        self.assertEqual(limits('10', '100'), (10, 100))
        for values in [('0','3'),('11','3'),('1','101'),('x','3')]:
            with self.assertRaises(ValueError): limits(*values)
        store=FakeClaims()
        now=dt.datetime(2026,12,6,10,5,tzinfo=dt.timezone.utc)
        self.assertTrue(reserve_quota(store,now,1,2))
        self.assertFalse(reserve_quota(store,now,1,2))
        self.assertTrue(reserve_quota(store,now+dt.timedelta(minutes=1),1,2))
        self.assertFalse(reserve_quota(store,now+dt.timedelta(minutes=2),1,2))

    def test_daily_limit_fifty(self):
        store=FakeClaims(); now=dt.datetime(2026,12,6,10,0,tzinfo=dt.timezone.utc)
        for i in range(50):
            self.assertTrue(reserve_quota(store,now+dt.timedelta(minutes=i),1,50))
        self.assertFalse(reserve_quota(store,now+dt.timedelta(minutes=50),1,50))

    def test_concurrent_daily_limit(self):
        store=FakeClaims(); now=dt.datetime(2026,12,6,10,0,tzinfo=dt.timezone.utc); results=[]
        threads=[threading.Thread(target=lambda i=i: results.append(reserve_quota(store,now+dt.timedelta(minutes=i),1,3))) for i in range(10)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(sum(results),3)

    def test_disabled_mode_does_not_fetch_or_send_message(self):
        event=self.event(); env={'GITHUB_EVENT_PATH':'unused','GITHUB_EVENT_NAME':'issue_comment','GITHUB_REPOSITORY':REPOSITORY,'GITHUB_REF':'refs/heads/main','GH_TOKEN':'fake','BRIDGE_AUTO_ENABLED':'false'}
        with patch.dict(os.environ,env), patch('builtins.open',mock_open(read_data=json.dumps(event))), patch('bridge.auto_job.github_request') as api, patch('bridge.auto_job.smtplib.SMTP_SSL') as smtp:
            main()
        smtp.assert_not_called()
        self.assertEqual(api.call_args.args[2]['body'],'自动发信已停用；没有发送邮件。')

    def test_closed_master_switch_blocks_even_when_auto_is_enabled(self):
        event=self.event()
        env={'GITHUB_EVENT_PATH':'unused','GITHUB_EVENT_NAME':'issue_comment','GITHUB_REPOSITORY':REPOSITORY,'GITHUB_REF':'refs/heads/main','GH_TOKEN':'fake','BRIDGE_AUTO_ENABLED':'true'}
        control={'number':10,'title':'[mail-bridge-control]','state':'closed','user':{'id':OWNER_ID}}
        def api(token,path,payload=None):
            if path == '/issues/10': return control
            if path == '/issues/11/comments': return {}
            raise AssertionError(path)
        with patch.dict(os.environ,env), patch('builtins.open',mock_open(read_data=json.dumps(event))), patch('bridge.auto_job.github_request',side_effect=api), patch('bridge.auto_job.smtplib.SMTP_SSL') as smtp:
            main()
        smtp.assert_not_called()

    def test_success_and_replay_in_mock_smtp(self):
        event=self.event(); now=event['comment']['created_at']; comment={'body':event['comment']['body'],'user':{'id':OWNER_ID},'created_at':now,'updated_at':now}
        control={'number':10,'title':'[mail-bridge-control]','state':'open','user':{'id':OWNER_ID}}
        env={'GITHUB_EVENT_PATH':'unused','GITHUB_EVENT_NAME':'issue_comment','GITHUB_REPOSITORY':REPOSITORY,'GITHUB_REF':'refs/heads/main','GH_TOKEN':'fake','BRIDGE_AUTO_ENABLED':'true','BRIDGE_PER_MINUTE':'1','BRIDGE_PER_DAY':'3','MAIL_USER':self.raw['sender'],'MAIL_PASSWORD':'fake','ENVELOPE_PRIVATE_KEY':self.private,'GITHUB_SHA':'a'*40}
        smtp=Mock(); smtp.__enter__=Mock(return_value=smtp); smtp.__exit__=Mock(return_value=None); smtp.send_message.return_value={}
        claims=Mock(); claims.claim.side_effect=[True,False]; claims.reserve_slot.return_value=True
        def api(token,path,payload=None):
            if path == '/issues/10': return control
            if path == '/issues/comments/123': return comment
            if path == '/issues/11': return self.issue
            if path == '/issues/11/comments': return {}
            raise AssertionError(path)
        with patch.dict(os.environ,env), patch('builtins.open',mock_open(read_data=json.dumps(event))), patch('bridge.auto_job.github_request',side_effect=api), patch('bridge.auto_job.GitHubClaims',return_value=claims), patch('bridge.auto_job.smtplib.SMTP_SSL',return_value=smtp):
            main(); main()
        smtp.send_message.assert_called_once()

    def test_exhausted_quota_blocks_smtp(self):
        event=self.event(); now=event['comment']['created_at']; comment={'body':event['comment']['body'],'user':{'id':OWNER_ID},'created_at':now,'updated_at':now}
        control={'number':10,'title':'[mail-bridge-control]','state':'open','user':{'id':OWNER_ID}}
        env={'GITHUB_EVENT_PATH':'unused','GITHUB_EVENT_NAME':'issue_comment','GITHUB_REPOSITORY':REPOSITORY,'GITHUB_REF':'refs/heads/main','GH_TOKEN':'fake','BRIDGE_AUTO_ENABLED':'true','BRIDGE_PER_MINUTE':'1','BRIDGE_PER_DAY':'3','MAIL_USER':self.raw['sender'],'MAIL_PASSWORD':'fake','ENVELOPE_PRIVATE_KEY':self.private,'GITHUB_SHA':'a'*40}
        claims=Mock(); claims.claim.return_value=True; claims.reserve_slot.return_value=False
        def api(token,path,payload=None):
            if path == '/issues/10': return control
            if path == '/issues/comments/123': return comment
            if path == '/issues/11': return self.issue
            if path == '/issues/11/comments': return {}
            raise AssertionError(path)
        with patch.dict(os.environ,env), patch('builtins.open',mock_open(read_data=json.dumps(event))), patch('bridge.auto_job.github_request',side_effect=api), patch('bridge.auto_job.GitHubClaims',return_value=claims), patch('bridge.auto_job.smtplib.SMTP_SSL') as smtp:
            with self.assertRaises(RuntimeError): main()
        smtp.assert_not_called()

    def test_automatic_qq_sender_uses_qq_credentials(self):
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        private=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode()
        public=key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
        raw=dict(self.raw,sender='12345@qq.com'); draft=Draft.from_untrusted(raw,raw['sender'])
        issue=dict(self.issue,body=json.dumps(encrypt(public,json.dumps(raw).encode())))
        event=self.event(); event['issue']=issue; event['comment']['body']='MAIL_BRIDGE_APPROVE_V1:'+draft.fingerprint()
        now=event['comment']['created_at']; comment={'body':event['comment']['body'],'user':{'id':OWNER_ID},'created_at':now,'updated_at':now}
        control={'number':10,'title':'[mail-bridge-control]','state':'open','user':{'id':OWNER_ID}}
        env={'GITHUB_EVENT_PATH':'unused','GITHUB_EVENT_NAME':'issue_comment','GITHUB_REPOSITORY':REPOSITORY,'GITHUB_REF':'refs/heads/main','GH_TOKEN':'fake','BRIDGE_AUTO_ENABLED':'true','BRIDGE_PER_MINUTE':'1','BRIDGE_PER_DAY':'3','MAIL_USER':self.raw['sender'],'MAIL_PASSWORD':'ts-test','QQ_MAIL_USER':raw['sender'],'QQ_MAIL_PASSWORD':'qq-test','ENVELOPE_PRIVATE_KEY':private,'GITHUB_SHA':'a'*40}
        smtp=Mock(); smtp.__enter__=Mock(return_value=smtp); smtp.__exit__=Mock(return_value=None); smtp.send_message.return_value={}
        claims=Mock(); claims.claim.return_value=True; claims.reserve_slot.return_value=True
        def api(token,path,payload=None):
            if path == '/issues/10': return control
            if path == '/issues/comments/123': return comment
            if path == '/issues/11': return issue
            if path == '/issues/11/comments': return {}
            raise AssertionError(path)
        with patch.dict(os.environ,env), patch('builtins.open',mock_open(read_data=json.dumps(event))), patch('bridge.auto_job.github_request',side_effect=api), patch('bridge.auto_job.GitHubClaims',return_value=claims), patch('bridge.auto_job.smtplib.SMTP_SSL',return_value=smtp) as connection:
            main()
        self.assertEqual(connection.call_args.args[:2],('smtp.qq.com',465))
        smtp.login.assert_called_once_with('12345@qq.com','qq-test')
        smtp.send_message.assert_called_once()

    def test_unconfigured_sender_is_reported_without_sending(self):
        event=self.event(); now=event['comment']['created_at']; comment={'body':event['comment']['body'],'user':{'id':OWNER_ID},'created_at':now,'updated_at':now}
        control={'number':10,'title':'[mail-bridge-control]','state':'open','user':{'id':OWNER_ID}}
        env={'GITHUB_EVENT_PATH':'unused','GITHUB_EVENT_NAME':'issue_comment','GITHUB_REPOSITORY':REPOSITORY,'GITHUB_REF':'refs/heads/main','GH_TOKEN':'fake','BRIDGE_AUTO_ENABLED':'true','MAIL_USER':'','MAIL_PASSWORD':'','QQ_MAIL_USER':'12345@qq.com','QQ_MAIL_PASSWORD':'qq-test','ENVELOPE_PRIVATE_KEY':self.private,'GITHUB_SHA':'a'*40}
        reports=[]
        def api(token,path,payload=None):
            if path == '/issues/10': return control
            if path == '/issues/comments/123': return comment
            if path == '/issues/11': return self.issue
            if path == '/issues/11/comments': reports.append(payload['body']); return {}
            raise AssertionError(path)
        with patch.dict(os.environ,env), patch('builtins.open',mock_open(read_data=json.dumps(event))), patch('bridge.auto_job.github_request',side_effect=api), patch('bridge.auto_job.smtplib.SMTP_SSL') as smtp:
            with self.assertRaises(ValueError): main()
        smtp.assert_not_called()
        self.assertEqual(reports,['发件账号未配置；没有发送邮件。请确认选用已配置的邮箱，并重新准备本次草稿。'])

    def test_automatic_gmail_routes_after_confirmation(self):
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        private=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode()
        public=key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
        for explicit, address, password in ((False, 'primary@gmail.com', 'primary-test'), (True, 'secondary@gmail.com', 'secondary-test')):
            with self.subTest(address=address):
                raw=dict(self.raw)
                if explicit: raw['sender']=address
                else: del raw['sender']
                draft=Draft.from_untrusted(dict(raw, sender=address),address)
                issue=dict(self.issue,body=json.dumps(encrypt(public,json.dumps(raw).encode())))
                event=self.event(); event['issue']=issue; event['comment']['body']='MAIL_BRIDGE_APPROVE_V1:'+draft.fingerprint()
                now=event['comment']['created_at']; comment={'body':event['comment']['body'],'user':{'id':OWNER_ID},'created_at':now,'updated_at':now}
                control={'number':10,'title':'[mail-bridge-control]','state':'open','user':{'id':OWNER_ID}}
                env={'GITHUB_EVENT_PATH':'unused','GITHUB_EVENT_NAME':'issue_comment','GITHUB_REPOSITORY':REPOSITORY,'GITHUB_REF':'refs/heads/main','GH_TOKEN':'fake','BRIDGE_AUTO_ENABLED':'true','GMAIL_PRIMARY_USER':'primary@gmail.com','GMAIL_PRIMARY_PASSWORD':'primary-test','GMAIL_SECONDARY_USER':'secondary@gmail.com','GMAIL_SECONDARY_PASSWORD':'secondary-test','ENVELOPE_PRIVATE_KEY':private,'GITHUB_SHA':'a'*40}
                smtp=Mock(); smtp.__enter__=Mock(return_value=smtp); smtp.__exit__=Mock(return_value=None); smtp.send_message.return_value={}
                claims=Mock(); claims.claim.return_value=True; claims.reserve_slot.return_value=True
                def api(token,path,payload=None):
                    if path == '/issues/10': return control
                    if path == '/issues/comments/123': return comment
                    if path == '/issues/11': return issue
                    if path == '/issues/11/comments': return {}
                    raise AssertionError(path)
                with patch.dict(os.environ,env), patch('builtins.open',mock_open(read_data=json.dumps(event))), patch('bridge.auto_job.github_request',side_effect=api), patch('bridge.auto_job.GitHubClaims',return_value=claims), patch('bridge.auto_job.smtplib.SMTP_SSL',return_value=smtp) as connection:
                    main()
                self.assertEqual(connection.call_args.args[:2],('smtp.gmail.com',465))
                smtp.login.assert_called_once_with(address,password)
                self.assertEqual(smtp.send_message.call_args.args[0]['From'],address)

if __name__ == '__main__': unittest.main()
