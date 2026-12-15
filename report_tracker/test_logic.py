import unittest
from datetime import datetime, timezone

from logic import COMMENT_LIMIT, describe_changes, render_message, report_ids_in, report_link, snapshot

LINK = "https://example.social/admin/reports/7"


def make_report(**overrides):
    report = {
        'assigned_account': None,
        'action_taken': False,
        'action_taken_by_account': None,
        'category': 'spam',
        'rules': [],
        'updated_at': datetime(2026, 1, 1, tzinfo=timezone.utc),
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


class ReportIdsInTest(unittest.TestCase):
    def test_finds_linked_report(self):
        self.assertEqual(report_ids_in(f"Link: {LINK}"), [7])

    def test_finds_several(self):
        text = "see https://a.social/admin/reports/12 and https://a.social/admin/reports/345"
        self.assertEqual(report_ids_in(text), [12, 345])

    def test_no_link_or_empty(self):
        self.assertEqual(report_ids_in("just a chat message"), [])
        self.assertEqual(report_ids_in(""), [])
        self.assertEqual(report_ids_in(None), [])

    def test_other_admin_pages_are_ignored(self):
        self.assertEqual(report_ids_in("https://a.social/admin/accounts/99"), [])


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


if __name__ == '__main__':
    unittest.main()
