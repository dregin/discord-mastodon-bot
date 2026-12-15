import unittest
from datetime import UTC, datetime, timedelta

from logic import (COMMENT_LIMIT, DISCORD_LIMIT, account_age, build_context, describe_account, describe_changes,
                   describe_history, linked_report_id, render_message, report_link, snapshot)

LINK = "https://example.social/admin/reports/7"


def make_report(**overrides):
    report = {
        'assigned_account': None,
        'action_taken': False,
        'action_taken_by_account': None,
        'category': 'spam',
        'rules': [],
        'updated_at': datetime(2026, 1, 1, tzinfo=UTC),
    }
    report.update(overrides)
    return report


def make_state(**overrides):
    state = snapshot(make_report())
    state.update(overrides)
    return state


class ReportLinkTest(unittest.TestCase):
    def test_builds_link(self):
        self.assertEqual(report_link("https://example.social", 7), LINK)

    def test_strips_trailing_slash(self):
        self.assertEqual(report_link("https://example.social/", 7), LINK)


class LinkedReportIdTest(unittest.TestCase):
    def test_link_on_the_last_line(self):
        self.assertEqual(linked_report_id(f"Report #7 (spam)\nComment: x\nLink: {LINK}"), 7)

    def test_message_that_is_only_a_link_line(self):
        self.assertEqual(linked_report_id(f"Link: {LINK}"), 7)

    def test_trailing_whitespace_is_fine(self):
        self.assertEqual(linked_report_id(f"Link: {LINK}\n"), 7)

    def test_a_link_in_the_comment_is_ignored(self):
        text = "Comment: see https://a.social/admin/reports/99\nLink: https://a.social/admin/reports/7"
        self.assertEqual(linked_report_id(text), 7)

    def test_a_fake_link_line_in_the_comment_is_ignored(self):
        text = "Comment: hi\nLink: https://a.social/admin/reports/99\nmore\nLink: https://a.social/admin/reports/7"
        self.assertEqual(linked_report_id(text), 7)

    def test_a_fake_link_line_in_the_comment_cannot_take_the_last_line(self):
        self.assertIsNone(linked_report_id("Comment: hi\nLink: https://a.social/admin/reports/99\nmore"))

    def test_link_with_text_after_it_is_ignored(self):
        self.assertIsNone(linked_report_id(f"Link: {LINK} and some more"))

    def test_chat_message_mentioning_a_report(self):
        self.assertIsNone(linked_report_id(f"has anyone looked at {LINK} yet?"))

    def test_no_link_or_empty(self):
        self.assertIsNone(linked_report_id("just a chat message"))
        self.assertIsNone(linked_report_id(""))
        self.assertIsNone(linked_report_id(None))

    def test_other_admin_pages_are_ignored(self):
        self.assertIsNone(linked_report_id("Link: https://a.social/admin/accounts/99"))


class SnapshotTest(unittest.TestCase):
    def test_unassigned_open_report(self):
        self.assertEqual(snapshot(make_report()), {
            'assigned': None,
            'action_taken': False,
            'action_taken_by': None,
            'category': 'spam',
            'rules': [],
            'updated_at': '2026-01-01T00:00:00+00:00',
        })

    def test_assigned_and_resolved(self):
        state = snapshot(make_report(assigned_account={'username': 'alice'},
                                     action_taken=True,
                                     action_taken_by_account={'username': 'bob'}))
        self.assertEqual(state['assigned'], 'alice')
        self.assertEqual(state['action_taken_by'], 'bob')
        self.assertTrue(state['action_taken'])

    def test_rules_are_sorted_by_text(self):
        state = snapshot(make_report(rules=[{'text': 'b'}, {'text': 'a'}]))
        self.assertEqual(state['rules'], ['a', 'b'])

    def test_missing_rules_key(self):
        report = make_report()
        del report['rules']
        self.assertEqual(snapshot(report)['rules'], [])


class DescribeChangesTest(unittest.TestCase):
    def test_no_changes(self):
        state = make_state()
        self.assertEqual(describe_changes(state, dict(state), LINK), [])

    def test_assigned(self):
        changes = describe_changes(make_state(), make_state(assigned='alice'), LINK)
        self.assertEqual(changes, ["Assigned to *alice*."])

    def test_unassigned(self):
        changes = describe_changes(make_state(assigned='alice'), make_state(), LINK)
        self.assertEqual(changes, ["Unassigned from *alice*."])

    def test_resolved_with_resolver(self):
        new = make_state(action_taken=True, action_taken_by='bob')
        self.assertEqual(describe_changes(make_state(), new, LINK), ["Resolved by *bob*."])

    def test_resolved_without_resolver(self):
        new = make_state(action_taken=True)
        self.assertEqual(describe_changes(make_state(), new, LINK), ["Resolved."])

    def test_reopened(self):
        old = make_state(action_taken=True, action_taken_by='bob')
        self.assertEqual(describe_changes(old, make_state(), LINK), ["Reopened."])

    def test_resolver_changed_while_resolved(self):
        old = make_state(action_taken=True, action_taken_by='bob')
        new = make_state(action_taken=True, action_taken_by='carol')
        self.assertEqual(describe_changes(old, new, LINK),
                         ["Resolved by *carol* (was *bob*)."])

    def test_category_changed(self):
        changes = describe_changes(make_state(), make_state(category='violation'), LINK)
        self.assertEqual(changes, ["Category changed from *spam* to *violation*."])

    def test_rules_added_and_removed(self):
        old = make_state(rules=['keep', 'drop'])
        new = make_state(rules=['keep', 'new'])
        self.assertEqual(describe_changes(old, new, LINK),
                         ["Rules added: new", "Rules removed: drop"])

    def test_multiple_changes_in_order(self):
        new = make_state(assigned='alice', action_taken=True, action_taken_by='alice', category='legal')
        self.assertEqual(describe_changes(make_state(), new, LINK), [
            "Assigned to *alice*.",
            "Resolved by *alice*.",
            "Category changed from *spam* to *legal*.",
        ])

    def test_only_updated_at_changed_reports_a_note(self):
        new = make_state(updated_at='2026-01-02T00:00:00+00:00')
        changes = describe_changes(make_state(), new, LINK)
        self.assertEqual(len(changes), 1)
        self.assertIn(LINK, changes[0])

    def test_updated_at_ignored_when_something_else_changed(self):
        new = make_state(assigned='alice', updated_at='2026-01-02T00:00:00+00:00')
        self.assertEqual(describe_changes(make_state(), new, LINK), ["Assigned to *alice*."])

    def test_baseline_without_updated_at_is_not_a_note(self):
        old = make_state()
        del old['updated_at']
        self.assertEqual(describe_changes(old, make_state(), LINK), [])


class RenderMessageTest(unittest.TestCase):
    def render(self, comment='Spammer', **state):
        return render_message(7, 'reporter', 'target', comment, make_state(**state), LINK)

    def test_open_unassigned(self):
        self.assertEqual(self.render(), (
            "🔴 **Open**\n"
            "Report #7 (spam) received from *reporter* against *target*.\n"
            "Comment: Spammer\n"
            f"Link: {LINK}"))

    def test_open_assigned(self):
        self.assertTrue(self.render(assigned='alice').startswith("🙋 **Open**, assigned to *alice*\n"))

    def test_resolved_with_resolver(self):
        self.assertTrue(self.render(action_taken=True, action_taken_by='bob')
                        .startswith("✅ **Resolved** by *bob*\n"))

    def test_resolved_without_resolver(self):
        self.assertTrue(self.render(action_taken=True).startswith("✅ **Resolved**\n"))

    def test_resolved_wins_over_assigned(self):
        message = self.render(action_taken=True, assigned='alice')
        self.assertTrue(message.startswith("✅ **Resolved**"))
        self.assertNotIn("assigned", message)

    def test_empty_comment(self):
        self.assertIn("Comment: (none)", self.render(comment=''))
        self.assertIn("Comment: (none)", self.render(comment=None))

    def test_long_comment_is_truncated(self):
        message = self.render(comment='x' * (COMMENT_LIMIT + 500))
        self.assertIn('x' * COMMENT_LIMIT + "\n", message)
        self.assertNotIn('x' * (COMMENT_LIMIT + 1), message)


NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def make_account(**overrides):
    account = {'username': 'someone', 'domain': None, 'created_at': datetime(2023, 12, 16, tzinfo=UTC),
               'statuses_count': 3256, 'followers_count': 58, 'confirmed': True, 'approved': True,
               'suspended': False, 'silenced': False, 'disabled': False, 'role': None,
               'email': 'secret@example.org', 'ip': '203.0.113.9', 'ips': [{'ip': '203.0.113.9'}]}
    account.update(overrides)
    return account


class AccountAgeTest(unittest.TestCase):
    def age(self, **delta):
        return account_age(NOW - timedelta(**delta), NOW)

    def test_ages(self):
        self.assertEqual(self.age(hours=5), "less than a day")
        self.assertEqual(self.age(days=1), "1 day")
        self.assertEqual(self.age(days=12), "12 days")
        self.assertEqual(self.age(days=45), "1 month")
        self.assertEqual(self.age(days=200), "6 months")

    def test_whole_calendar_months_and_years(self):
        def since(year, month, day, hour=12):
            return account_age(datetime(year, month, day, hour, tzinfo=UTC), NOW)  # NOW is 15 December 2026, 12:00
        self.assertEqual(since(2025, 12, 15), "1 year")
        self.assertEqual(since(2025, 12, 16), "11 months")  # a day short of a year
        self.assertEqual(since(2023, 12, 16, 17), "2 years 11 months")  # the case that used to say 2 years 12 months
        self.assertEqual(since(2023, 12, 15), "3 years")
        self.assertEqual(since(2023, 9, 14), "3 years 3 months")
        self.assertEqual(since(2026, 11, 16), "29 days")
        self.assertEqual(since(2026, 11, 15), "1 month")

    def test_a_date_in_the_future_is_not_negative(self):
        self.assertEqual(account_age(NOW + timedelta(days=2), NOW), "less than a day")


class DescribeAccountTest(unittest.TestCase):
    def test_local_account(self):
        self.assertEqual(describe_account(make_account(), NOW),
                         "local, account 2 years 11 months old, 3,256 posts, 58 followers")

    def test_remote_account_shows_its_domain(self):
        text = describe_account(make_account(domain='mastodon.social'), NOW)
        self.assertTrue(text.startswith("remote (mastodon.social), "))

    def test_singular_figures(self):
        text = describe_account(make_account(statuses_count=1, followers_count=1), NOW)
        self.assertIn("1 post,", text)
        self.assertTrue(text.endswith("1 follower"))

    def test_flags(self):
        text = describe_account(make_account(suspended=True, silenced=True), NOW)
        self.assertTrue(text.endswith("suspended, silenced"))

    def test_staff_bots_and_unconfirmed(self):
        account = make_account(role={'name': 'Moderator'}, bot=True, confirmed=False, approved=False)
        text = describe_account(account, NOW)
        for part in ("staff: Moderator", "bot", "email not confirmed", "not approved yet"):
            self.assertIn(part, text)

    def test_figures_fall_back_to_the_nested_profile(self):
        account = make_account(statuses_count=None, followers_count=None,
                               account={'statuses_count': 7, 'followers_count': 2})
        self.assertIn("7 posts, 2 followers", describe_account(account, NOW))

    def test_missing_details_are_left_out(self):
        self.assertEqual(describe_account({'username': 'x'}, NOW), "local")

    def test_private_details_never_appear(self):
        text = describe_account(make_account(), NOW)
        for secret in ('secret@example.org', '203.0.113.9', 'example.org'):
            self.assertNotIn(secret, text)


class DescribeHistoryTest(unittest.TestCase):
    def test_none(self):
        self.assertEqual(describe_history((0, 0), "against this account"), "No earlier reports against this account.")

    def test_one(self):
        self.assertEqual(describe_history((0, 1), "from this reporter"),
                         "1 earlier report from this reporter (0 open, 1 resolved).")

    def test_several(self):
        self.assertEqual(describe_history((2, 3), "against this account"),
                         "5 earlier reports against this account (2 open, 3 resolved).")

    def test_a_capped_lookup_shows_a_plus(self):
        self.assertEqual(describe_history((0, 40), "x", cap=40), "40+ earlier reports x (0 open, 40+ resolved).")


class BuildContextTest(unittest.TestCase):
    REPORT = {'account': make_account(username='reporter'), 'target_account': make_account(domain='mastodon.social')}

    def test_with_histories(self):
        context = build_context(self.REPORT, NOW, (1, 0), (0, 4))
        self.assertTrue(context['target'].startswith("remote (mastodon.social), account"))
        self.assertTrue(context['target'].endswith("1 earlier report against this account (1 open, 0 resolved)."))
        self.assertTrue(context['reporter'].endswith("4 earlier reports from this reporter (0 open, 4 resolved)."))

    def test_without_histories(self):
        context = build_context(self.REPORT, NOW)
        self.assertNotIn("earlier", context['target'] + context['reporter'])

    def test_each_line_is_kept_short(self):
        report = {'account': make_account(role={'name': 'x' * 1000}), 'target_account': make_account()}
        self.assertLessEqual(len(build_context(report, NOW)['reporter']), 300)


class RenderWithContextTest(unittest.TestCase):
    CONTEXT = {'target': "remote (mastodon.social), account 1 day old", 'reporter': "local, account 2 years old"}

    def render(self, comment='Spammer', context=CONTEXT, **state):
        return render_message(7, 'reporter', 'target', comment, make_state(**state), LINK, context)

    def test_context_goes_between_the_report_line_and_the_comment(self):
        self.assertEqual(self.render(), (
            "🔴 **Open**\n"
            "Report #7 (spam) received from *reporter* against *target*.\n"
            "Reported account: remote (mastodon.social), account 1 day old\n"
            "Reporter: local, account 2 years old\n"
            "Comment: Spammer\n"
            f"Link: {LINK}"))

    def test_the_link_stays_the_last_line_so_old_messages_can_be_found(self):
        self.assertEqual(linked_report_id(self.render()), 7)

    def test_a_message_with_a_huge_comment_still_fits_in_discord(self):
        for context in (None, {'target': 'x' * 300, 'reporter': 'y' * 300}):
            message = self.render(comment='z' * 5000, context=context)
            self.assertLessEqual(len(message), DISCORD_LIMIT)
            self.assertEqual(linked_report_id(message), 7)

    def test_a_long_comment_is_still_cut_at_the_usual_limit_when_there_is_room(self):
        self.assertIn('z' * COMMENT_LIMIT + "\n", self.render(comment='z' * 5000, context=None))

    def test_no_context_gives_the_old_format(self):
        self.assertNotIn("Reported account", self.render(context=None))


if __name__ == '__main__':
    unittest.main()
