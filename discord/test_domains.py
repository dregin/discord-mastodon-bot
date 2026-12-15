import unittest
from datetime import UTC, datetime

from domains import (block_domain, count_domain_accounts, covers_own_instance, describe_block, domain_info,
                     find_block, format_info, normalize_domain, unblock_domain)


class NormalizeDomainTest(unittest.TestCase):
    def test_plain_domains(self):
        self.assertEqual(normalize_domain("Example.COM"), "example.com")
        self.assertEqual(normalize_domain("  sub.example.com. "), "sub.example.com")
        self.assertEqual(normalize_domain("test_domain.com"), "test_domain.com")

    def test_international_names_become_punycode(self):
        self.assertEqual(normalize_domain("bücher.example"), "xn--bcher-kva.example")

    def test_things_that_are_not_domains(self):
        for bad in ("", None, "localhost", "https://example.com", "example.com/path", "user@example.com",
                    "*.example.com", "exa mple.com", "example..com", "-bad.com", "1.2.3.4", "example.com:8080",
                    "@everyone", "a" * 64 + ".com", ("a." * 130) + "com"):
            self.assertIsNone(normalize_domain(bad), bad)


class OwnInstanceTest(unittest.TestCase):
    def test_blocking_ourselves_or_a_parent(self):
        self.assertTrue(covers_own_instance("mastodon.ie", "mastodon.ie"))
        self.assertTrue(covers_own_instance("ie", "mastodon.ie"))
        self.assertTrue(covers_own_instance("example.com", "social.example.com"))

    def test_others_are_fine(self):
        self.assertFalse(covers_own_instance("evil.com", "mastodon.ie"))
        self.assertFalse(covers_own_instance("stodon.ie", "mastodon.ie"))  # a suffix, but not a parent domain
        self.assertFalse(covers_own_instance("social.mastodon.ie", "mastodon.ie"))


BLOCK = {'id': '7', 'domain': 'bad.example', 'severity': 'suspend', 'reject_media': True, 'reject_reports': False,
         'obfuscate': False, 'private_comment': 'spam farm', 'public_comment': None,
         'created_at': datetime(2026, 3, 4, tzinfo=UTC)}


class FindBlockTest(unittest.TestCase):
    def test_exact_match_only(self):
        other = {**BLOCK, 'id': '8', 'domain': 'sub.bad.example'}
        self.assertEqual(find_block([other, BLOCK], 'bad.example')['id'], '7')
        self.assertIsNone(find_block([other], 'bad.example'))
        self.assertIsNone(find_block([], 'bad.example'))


class FormatTest(unittest.TestCase):
    def test_describe_block(self):
        self.assertEqual(describe_block(BLOCK),
                         "suspend (no federation, its accounts' data is removed), media rejected")

    def test_info_for_a_blocked_domain(self):
        text = format_info('bad.example', BLOCK, '1,234')
        self.assertIn("Blocked: suspend", text)
        self.assertIn("Since 2026-03-04", text)
        self.assertIn("Moderator comment: spam farm", text)
        self.assertNotIn("Public reason", text)
        self.assertIn("Known accounts from this domain: 1,234", text)

    def test_info_for_a_domain_that_is_not_blocked(self):
        text = format_info('fine.example', None)
        self.assertIn("Not blocked", text)
        self.assertNotIn("Known accounts", text)


class FakeMastodon:
    """Remembers what it was asked to do, in place of a real Mastodon.py client."""
    PAGE = 100  # what the real server sends at a time, however many are asked for

    def __init__(self, blocks=(), accounts=None):
        self.blocks, self.accounts, self.created, self.deleted = list(blocks), accounts, [], []

    @staticmethod
    def page(items, max_id):
        items = sorted(items, key=lambda item: int(item['id']), reverse=True)
        if max_id is not None:
            items = [item for item in items if int(item['id']) < int(max_id)]
        return items[:FakeMastodon.PAGE]

    def admin_domain_blocks(self, limit=None, max_id=None):
        return self.page(self.blocks, max_id)

    def admin_accounts_v2(self, max_id=None, **kwargs):
        if self.accounts is None:
            raise PermissionError("This action is outside the authorized scopes")
        return self.page([{'id': str(n)} for n in range(1, self.accounts + 1)], max_id)

    def admin_create_domain_block(self, domain, **kwargs):
        self.created.append((domain, kwargs))

    def admin_delete_domain_block(self, block_id):
        self.deleted.append(block_id)


class CommandsTest(unittest.TestCase):
    def test_block_creates_it_and_records_who(self):
        m = FakeMastodon()
        message = block_domain(m, 'bad.example', 'suspend', 'dregin')
        self.assertEqual(m.created, [('bad.example', {'severity': 'suspend',
                                                      'private_comment': 'Blocked from Discord by dregin'})])
        self.assertIn("Blocked bad.example: suspend", message)

    def test_blocking_twice_changes_nothing(self):
        m = FakeMastodon([BLOCK])
        self.assertIn("already blocked", block_domain(m, 'bad.example', 'silence', 'dregin'))
        self.assertEqual(m.created, [])

    def test_unblock_deletes_the_matching_block_only(self):
        m = FakeMastodon([{**BLOCK, 'id': '8', 'domain': 'other.example'}, BLOCK])
        message = unblock_domain(m, 'bad.example')
        self.assertEqual(m.deleted, ['7'])
        self.assertIn("Removed bad.example", message)

    def test_unblock_of_an_unblocked_domain(self):
        m = FakeMastodon([BLOCK])
        self.assertIn("is not on the block list", unblock_domain(m, 'fine.example'))
        self.assertEqual(m.deleted, [])

    def test_info_counts_accounts_when_it_may(self):
        text = domain_info(FakeMastodon([BLOCK], accounts=3), 'bad.example')
        self.assertIn("Known accounts from this domain: 3", text)

    def test_every_page_of_blocks_is_read(self):
        many = [{**BLOCK, 'id': str(n), 'domain': f'd{n}.example'} for n in range(1, 251)]
        m = FakeMastodon(many)
        self.assertIn("is not on the block list", unblock_domain(m, 'fine.example'))
        self.assertIn("Removed d1.example", unblock_domain(m, 'd1.example'))  # on the third page
        self.assertEqual(m.deleted, ['1'])

    def test_a_huge_account_count_is_capped_and_says_so(self):
        self.assertEqual(count_domain_accounts(FakeMastodon(accounts=3500), 'x.example'), "3,000 or more")
        self.assertEqual(count_domain_accounts(FakeMastodon(accounts=250), 'x.example'), "250")

    def test_info_still_works_without_the_accounts_scope(self):
        text = domain_info(FakeMastodon([BLOCK], accounts=None), 'bad.example')
        self.assertIn("Blocked: suspend", text)
        self.assertNotIn("Known accounts", text)


if __name__ == '__main__':
    unittest.main()
