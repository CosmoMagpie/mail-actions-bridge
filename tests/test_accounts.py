import unittest
from bridge.accounts import configured_accounts, resolve_sender


class AccountsTests(unittest.TestCase):
    def setUp(self):
        self.env = {'MAIL_USER': 'student@example.invalid', 'MAIL_PASSWORD': 'ts-secret', 'QQ_MAIL_USER': '12345@qq.com', 'QQ_MAIL_PASSWORD': 'qq-secret'}

    def test_resolve_separate_accounts_and_fixed_hosts(self):
        accounts = configured_accounts(self.env)
        a = resolve_sender({'sender': 'student@example.invalid'}, accounts)
        b = resolve_sender({'sender': '12345@qq.com'}, accounts)
        self.assertEqual((a.smtp_host, a.password), ('mails.tsinghua.edu.cn', 'ts-secret'))
        self.assertEqual((b.smtp_host, b.password), ('smtp.qq.com', 'qq-secret'))
        self.assertNotIn('qq-secret', repr(b))

    def test_unconfigured_or_spoofed_sender_rejected(self):
        accounts = configured_accounts(self.env)
        for value in ('other@qq.com', 'student@example.invalid,other@qq.com'):
            with self.assertRaises(ValueError): resolve_sender({'sender': value}, accounts)

    def test_adding_qq_user_before_its_secret_does_not_disable_existing_account(self):
        accounts = configured_accounts({'MAIL_USER':'student@example.invalid','MAIL_PASSWORD':'secret','QQ_MAIL_USER':'12345@qq.com'})
        self.assertIn('student@example.invalid', accounts)
        with self.assertRaises(ValueError): resolve_sender({'sender':'12345@qq.com'}, accounts)

    def test_duplicate_accounts_rejected(self):
        with self.assertRaises(ValueError):
            configured_accounts(dict(self.env, QQ_MAIL_USER='STUDENT@example.invalid'))

    def test_missing_credentials_rejected(self):
        with self.assertRaises(ValueError): configured_accounts({})

    def test_gmail_identities_and_default_route_independently(self):
        env = dict(self.env, GMAIL_PRIMARY_USER='primary@gmail.com', GMAIL_PRIMARY_PASSWORD='primary-test', GMAIL_SECONDARY_USER='secondary@gmail.com', GMAIL_SECONDARY_PASSWORD='secondary-test')
        accounts = configured_accounts(env)
        primary = resolve_sender({}, accounts, env['GMAIL_PRIMARY_USER'])
        secondary = resolve_sender({'sender': 'SECONDARY@gmail.com'}, accounts, env['GMAIL_PRIMARY_USER'])
        self.assertEqual((primary.smtp_host, primary.smtp_port, primary.password), ('smtp.gmail.com', 465, 'primary-test'))
        self.assertEqual((secondary.smtp_host, secondary.password), ('smtp.gmail.com', 'secondary-test'))
        self.assertNotIn('secondary-test', repr(secondary))
        for sender in ('', None, 'unknown@gmail.com'):
            with self.subTest(sender=sender), self.assertRaises(ValueError):
                resolve_sender({'sender': sender}, accounts, env['GMAIL_PRIMARY_USER'])

    def test_missing_default_never_falls_back_to_another_account(self):
        accounts = configured_accounts(self.env)
        with self.assertRaises(ValueError): resolve_sender({}, accounts)
        with self.assertRaises(ValueError): resolve_sender({}, accounts, 'primary@gmail.com')

    def test_incomplete_or_duplicate_gmail_account(self):
        accounts = configured_accounts(dict(self.env, GMAIL_PRIMARY_USER='primary@gmail.com'))
        self.assertNotIn('primary@gmail.com', accounts)
        with self.assertRaises(ValueError):
            configured_accounts(dict(self.env, GMAIL_PRIMARY_USER='student@example.invalid', GMAIL_PRIMARY_PASSWORD='test'))

if __name__ == '__main__': unittest.main()
