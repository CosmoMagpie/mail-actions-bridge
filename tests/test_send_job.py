import json
import base64
import hashlib
import os
import unittest
from unittest.mock import Mock, mock_open, patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from bridge.draft import Draft
from bridge.attachments import encrypt_file
from bridge.envelope import encrypt
from bridge.send_job import OWNER_ID, REPOSITORY, TITLE, control_enabled, load_draft, main, unique_json, validate_event


class SendJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        cls.public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        cls.raw = {'sender': 'owner@example.invalid', 'recipient': 'recipient@example.invalid', 'subject': 'Hello', 'body': 'Test body'}
        envelope = encrypt(cls.public, json.dumps(cls.raw).encode())
        cls.issue = {'title': TITLE, 'state': 'open', 'user': {'id': OWNER_ID}, 'body': json.dumps(envelope)}
        cls.event = {'sender': {'id': OWNER_ID}, 'repository': {'full_name': REPOSITORY}}

    def test_valid_dispatch_and_draft(self):
        self.assertTrue(validate_event(self.event, REPOSITORY, 'refs/heads/main', 'workflow_dispatch'))
        self.assertEqual(load_draft(self.issue, self.private, self.raw['sender']).recipient, self.raw['recipient'])

    def test_non_manual_and_wrong_actor_fail(self):
        self.assertFalse(validate_event(self.event, REPOSITORY, 'refs/heads/main', 'issues'))
        self.assertFalse(validate_event({'sender': {'id': 1}, 'repository': {'full_name': REPOSITORY}}, REPOSITORY, 'refs/heads/main', 'workflow_dispatch'))

    def test_closed_and_sender_mismatch_fail(self):
        with self.assertRaises(ValueError):
            load_draft(dict(self.issue, state='closed'), self.private, self.raw['sender'])
        with self.assertRaises(ValueError):
            load_draft(self.issue, self.private, 'other@example.invalid')

    def test_duplicate_json_keys_rejected(self):
        with self.assertRaises(ValueError):
            unique_json('{"body":"a","body":"b"}')

    def test_master_switch_requires_open_control_issue(self):
        control = {'number': 10, 'title': '[mail-bridge-control]', 'state': 'open', 'user': {'id': OWNER_ID}}
        with patch('bridge.send_job.CONTROL_NUMBER', 10):
            self.assertTrue(control_enabled('test', lambda *args: control))
            self.assertFalse(control_enabled('test', lambda *args: dict(control, state='closed')))
            self.assertFalse(control_enabled('test', lambda *args: dict(control, title='other')))

    def test_simulated_full_delivery_and_replay(self):
        draft = Draft.from_untrusted(self.raw, self.raw['sender'])
        env = {'GITHUB_EVENT_PATH': 'unused', 'GITHUB_REPOSITORY': REPOSITORY, 'GITHUB_REF': 'refs/heads/main', 'GITHUB_EVENT_NAME': 'workflow_dispatch', 'TASK_NUMBER': '1', 'APPROVED_DIGEST': draft.fingerprint(), 'GH_TOKEN': 'test', 'MAIL_USER': self.raw['sender'], 'MAIL_PASSWORD': 'test', 'ENVELOPE_PRIVATE_KEY': self.private, 'GITHUB_SHA': 'a' * 40}
        claims = Mock()
        claims.claim.side_effect = [True, False]
        smtp = Mock()
        smtp.__enter__ = Mock(return_value=smtp)
        smtp.__exit__ = Mock(return_value=None)
        smtp.send_message.return_value = {}
        with patch.dict(os.environ, env), patch('builtins.open', mock_open(read_data=json.dumps(self.event))), patch('bridge.send_job.github_request', side_effect=[self.issue, {}, self.issue, {}]) as api, patch('bridge.send_job.control_enabled', return_value=True), patch('bridge.send_job.GitHubClaims', return_value=claims), patch('bridge.send_job.smtplib.SMTP_SSL', return_value=smtp):
            main()
            main()
        smtp.send_message.assert_called_once()
        self.assertEqual(api.call_args.args[2]['body'], 'This task was already attempted; no new email was sent.')

    def test_mismatched_approval_never_contacts_smtp(self):
        env = {'GITHUB_EVENT_PATH': 'unused', 'GITHUB_REPOSITORY': REPOSITORY, 'GITHUB_REF': 'refs/heads/main', 'GITHUB_EVENT_NAME': 'workflow_dispatch', 'TASK_NUMBER': '1', 'APPROVED_DIGEST': '0' * 64, 'GH_TOKEN': 'test', 'MAIL_USER': self.raw['sender'], 'MAIL_PASSWORD': 'test', 'ENVELOPE_PRIVATE_KEY': self.private, 'GITHUB_SHA': 'a' * 40}
        with patch.dict(os.environ, env), patch('builtins.open', mock_open(read_data=json.dumps(self.event))), patch('bridge.send_job.github_request', return_value=self.issue), patch('bridge.send_job.control_enabled', return_value=True), patch('bridge.send_job.smtplib.SMTP_SSL') as smtp:
            with self.assertRaises(ValueError):
                main()
        smtp.assert_not_called()

    def test_simulated_delivery_with_large_encrypted_pdf(self):
        data = b'%PDF-1.7\n' + b'x' * 4_727_500
        encrypted, key, nonce = encrypt_file(data)
        attachment = {'filename': 'resume.pdf', 'content_type': 'application/pdf', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'blob_sha': 'a' * 40, 'key': key, 'nonce': nonce}
        raw = dict(self.raw, attachments=[attachment])
        draft = Draft.from_untrusted(raw, self.raw['sender'])
        issue = dict(self.issue, body=json.dumps(encrypt(self.public, json.dumps(raw).encode())))
        blob = {'encoding': 'base64', 'content': base64.b64encode(encrypted).decode()}
        env = {'GITHUB_EVENT_PATH': 'unused', 'GITHUB_REPOSITORY': REPOSITORY, 'GITHUB_REF': 'refs/heads/main', 'GITHUB_EVENT_NAME': 'workflow_dispatch', 'TASK_NUMBER': '1', 'APPROVED_DIGEST': draft.fingerprint(), 'GH_TOKEN': 'test', 'MAIL_USER': self.raw['sender'], 'MAIL_PASSWORD': 'test', 'ENVELOPE_PRIVATE_KEY': self.private, 'GITHUB_SHA': 'a' * 40}
        smtp = Mock()
        smtp.__enter__ = Mock(return_value=smtp)
        smtp.__exit__ = Mock(return_value=None)
        smtp.send_message.return_value = {}
        with patch.dict(os.environ, env), patch('builtins.open', mock_open(read_data=json.dumps(self.event))), patch('bridge.send_job.github_request', side_effect=[issue, blob, {}]), patch('bridge.send_job.control_enabled', return_value=True), patch('bridge.send_job.GitHubClaims') as claims, patch('bridge.send_job.smtplib.SMTP_SSL', return_value=smtp):
            claims.return_value.claim.return_value = True
            main()
        message = smtp.send_message.call_args.args[0]
        pdf = next(message.iter_attachments())
        self.assertEqual(pdf.get_payload(decode=True), data)
        self.assertEqual(pdf.get_filename(), 'resume.pdf')

    def test_qq_account_selects_qq_smtp(self):
        raw = dict(self.raw, sender='12345@qq.com')
        draft = Draft.from_untrusted(raw, raw['sender'])
        issue = dict(self.issue, body=json.dumps(encrypt(self.public, json.dumps(raw).encode())))
        env = {'GITHUB_EVENT_PATH': 'unused', 'GITHUB_REPOSITORY': REPOSITORY, 'GITHUB_REF': 'refs/heads/main', 'GITHUB_EVENT_NAME': 'workflow_dispatch', 'TASK_NUMBER': '1', 'APPROVED_DIGEST': draft.fingerprint(), 'GH_TOKEN': 'test', 'MAIL_USER': self.raw['sender'], 'MAIL_PASSWORD': 'ts-test', 'QQ_MAIL_USER': raw['sender'], 'QQ_MAIL_PASSWORD': 'qq-test', 'ENVELOPE_PRIVATE_KEY': self.private, 'GITHUB_SHA': 'a' * 40}
        smtp = Mock(); smtp.__enter__ = Mock(return_value=smtp); smtp.__exit__ = Mock(return_value=None); smtp.send_message.return_value = {}
        with patch.dict(os.environ, env), patch('builtins.open', mock_open(read_data=json.dumps(self.event))), patch('bridge.send_job.github_request', side_effect=[issue, {}]), patch('bridge.send_job.control_enabled', return_value=True), patch('bridge.send_job.GitHubClaims') as claims, patch('bridge.send_job.smtplib.SMTP_SSL', return_value=smtp) as connection:
            claims.return_value.claim.return_value = True
            main()
        self.assertEqual(connection.call_args.args[:2], ('smtp.qq.com', 465))
        smtp.login.assert_called_once_with('12345@qq.com', 'qq-test')
        smtp.send_message.assert_called_once()

    def test_gmail_default_and_secondary_use_corresponding_smtp_credentials(self):
        for sender, expected in ((None, 'primary@gmail.com'), ('secondary@gmail.com', 'secondary@gmail.com')):
            with self.subTest(sender=sender):
                raw = dict(self.raw)
                if sender is None: del raw['sender']
                else: raw['sender'] = sender
                draft = Draft.from_untrusted(dict(raw, sender=expected), expected)
                issue = dict(self.issue, body=json.dumps(encrypt(self.public, json.dumps(raw).encode())))
                env = {'GITHUB_EVENT_PATH': 'unused', 'GITHUB_REPOSITORY': REPOSITORY, 'GITHUB_REF': 'refs/heads/main', 'GITHUB_EVENT_NAME': 'workflow_dispatch', 'TASK_NUMBER': '1', 'APPROVED_DIGEST': draft.fingerprint(), 'GH_TOKEN': 'test', 'GMAIL_PRIMARY_USER': 'primary@gmail.com', 'GMAIL_PRIMARY_PASSWORD': 'primary-test', 'GMAIL_SECONDARY_USER': 'secondary@gmail.com', 'GMAIL_SECONDARY_PASSWORD': 'secondary-test', 'ENVELOPE_PRIVATE_KEY': self.private, 'GITHUB_SHA': 'a' * 40}
                smtp = Mock(); smtp.__enter__ = Mock(return_value=smtp); smtp.__exit__ = Mock(return_value=None); smtp.send_message.return_value = {}
                with patch.dict(os.environ, env, clear=True), patch('builtins.open', mock_open(read_data=json.dumps(self.event))), patch('bridge.send_job.github_request', side_effect=[issue, {}]), patch('bridge.send_job.control_enabled', return_value=True), patch('bridge.send_job.GitHubClaims') as claims, patch('bridge.send_job.smtplib.SMTP_SSL', return_value=smtp) as connection:
                    claims.return_value.claim.return_value = True
                    main()
                self.assertEqual(connection.call_args.args[:2], ('smtp.gmail.com', 465))
                smtp.login.assert_called_once_with(expected, 'primary-test' if sender is None else 'secondary-test')
                self.assertEqual(smtp.send_message.call_args.args[0]['From'], expected)

    def test_draft_cannot_override_smtp_server(self):
        from bridge.accounts import configured_accounts
        from bridge.send_job import load_account_draft
        raw = dict(self.raw, smtp_host='attacker.invalid')
        issue = dict(self.issue, body=json.dumps(encrypt(self.public, json.dumps(raw).encode())))
        accounts = configured_accounts({'MAIL_USER': self.raw['sender'], 'MAIL_PASSWORD': 'test'})
        with self.assertRaises(ValueError): load_account_draft(issue, self.private, accounts)

if __name__ == '__main__':
    unittest.main()
