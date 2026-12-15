import io
import json
import os
import tempfile
import time
import unittest
from urllib.error import HTTPError

from common import health
from common.instance import lookup_local_account
from common.migrate import classify


class HealthTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'healthy')

    def tearDown(self):
        self.dir.cleanup()

    def test_unhealthy_before_the_first_touch(self):
        self.assertFalse(health.is_healthy(self.path))

    def test_healthy_after_a_touch(self):
        health.touch(self.path)
        self.assertTrue(health.is_healthy(self.path))

    def test_unhealthy_when_the_touch_is_too_old(self):
        health.touch(self.path)
        later = time.time() + 121
        self.assertFalse(health.is_healthy(self.path, max_age=120, now=later))
        self.assertTrue(health.is_healthy(self.path, max_age=120, now=later - 2))

    def test_touch_refreshes_an_old_file(self):
        health.touch(self.path)
        old = time.time() - 1000
        os.utime(self.path, (old, old))
        self.assertFalse(health.is_healthy(self.path))
        health.touch(self.path)
        self.assertTrue(health.is_healthy(self.path))

    def test_touch_survives_an_unwritable_path(self):
        health.touch(os.path.join(self.dir.name, 'missing', 'healthy'))


class ClassifyTest(unittest.TestCase):
    def test_watched_user(self):
        self.assertEqual(classify({'purpose': 'user_tracking', 'username': 'alice'}), 'user')

    def test_report(self):
        self.assertEqual(classify({'report_id': 5, 'reporter': 'a'}), 'report')

    def test_user_without_a_username_is_not_copied(self):
        self.assertIsNone(classify({'purpose': 'user_tracking'}))

    def test_unrecognised(self):
        self.assertIsNone(classify({'something': 'else'}))


def fake_opener(body=None, error=None):
    calls = []

    def opener(request, timeout):
        calls.append((request.full_url, timeout))
        if error is not None:
            raise error
        return io.BytesIO(json.dumps(body).encode())
    opener.calls = calls
    return opener


class LookupLocalAccountTest(unittest.TestCase):
    BASE = 'https://example.social/'

    def test_returns_the_name_as_the_instance_spells_it(self):
        opener = fake_opener({'username': 'DregoTest', 'acct': 'DregoTest'})
        self.assertEqual(lookup_local_account(self.BASE, 'dregotest', opener=opener), 'DregoTest')
        self.assertEqual(opener.calls[0][0], 'https://example.social/api/v1/accounts/lookup?acct=dregotest')

    def test_accepts_a_leading_at(self):
        opener = fake_opener({'username': 'alice', 'acct': 'alice'})
        self.assertEqual(lookup_local_account(self.BASE, ' @alice ', opener=opener), 'alice')
        self.assertIn('acct=alice', opener.calls[0][0])

    def test_unknown_account(self):
        error = HTTPError('url', 404, 'Not Found', {}, None)
        self.assertIsNone(lookup_local_account(self.BASE, 'nobody', opener=fake_opener(error=error)))

    def test_other_http_errors_are_raised(self):
        error = HTTPError('url', 503, 'Unavailable', {}, None)
        with self.assertRaises(HTTPError):
            lookup_local_account(self.BASE, 'alice', opener=fake_opener(error=error))

    def test_network_errors_are_raised(self):
        with self.assertRaises(OSError):
            lookup_local_account(self.BASE, 'alice', opener=fake_opener(error=OSError("no route")))

    def test_remote_accounts_are_refused_without_asking(self):
        opener = fake_opener({'username': 'bob', 'acct': 'bob@other.example'})
        self.assertIsNone(lookup_local_account(self.BASE, 'bob@other.example', opener=opener))
        self.assertEqual(opener.calls, [])

    def test_a_remote_account_in_the_answer_is_refused(self):
        opener = fake_opener({'username': 'bob', 'acct': 'bob@other.example'})
        self.assertIsNone(lookup_local_account(self.BASE, 'bob', opener=opener))

    def test_junk_is_refused_without_asking(self):
        opener = fake_opener({'username': 'x', 'acct': 'x'})
        for name in ('', '   ', '@', 'a/b'):
            self.assertIsNone(lookup_local_account(self.BASE, name, opener=opener))
        self.assertEqual(opener.calls, [])

    def test_the_name_is_url_encoded(self):
        opener = fake_opener({'username': 'a&b', 'acct': 'a&b'})
        lookup_local_account(self.BASE, 'a&b', opener=opener)
        self.assertIn('acct=a%26b', opener.calls[0][0])


if __name__ == '__main__':
    unittest.main()
