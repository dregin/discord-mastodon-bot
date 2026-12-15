import unittest
from types import SimpleNamespace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from reminders import (due_reminders, format_age, format_reminder, format_summary, in_active_hours, parse_active_hours,
                       reported_at, summary_due)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
HOURS = timedelta(hours=1)


def link_for(report_id):
    return f"https://example.social/admin/reports/{report_id}"


def make_doc(report_id=1, hours_old=20, assigned=None, action_taken=False, **extra):
    doc = {'report_id': report_id, 'reporter': 'alice', 'reportee': 'bob', 'action_taken': action_taken,
           'reported_at': NOW - hours_old * HOURS,
           'state': {'assigned': assigned, 'category': 'spam', 'action_taken': action_taken}}
    doc.update(extra)
    return doc


class DueRemindersTest(unittest.TestCase):
    def due(self, docs, stale=12, repeat=24):
        return [d['report_id'] for d in due_reminders(docs, NOW, stale * HOURS, repeat * HOURS)]

    def test_an_old_unassigned_report_is_due(self):
        self.assertEqual(self.due([make_doc(1, hours_old=13)]), [1])

    def test_a_young_report_is_not(self):
        self.assertEqual(self.due([make_doc(1, hours_old=11)]), [])

    def test_exactly_at_the_limit_is_due(self):
        self.assertEqual(self.due([make_doc(1, hours_old=12)]), [1])

    def test_assigned_resolved_and_missing_reports_are_left_alone(self):
        docs = [make_doc(1, assigned='carol'), make_doc(2, action_taken=True), make_doc(3, missing=True)]
        self.assertEqual(self.due(docs), [])

    def test_a_report_just_reminded_about_waits(self):
        self.assertEqual(self.due([make_doc(1, last_reminded_at=NOW - 3 * HOURS)]), [])

    def test_it_is_reminded_again_after_the_repeat_period(self):
        self.assertEqual(self.due([make_doc(1, last_reminded_at=NOW - 25 * HOURS)]), [1])

    def test_a_stored_naive_time_is_read_as_utc(self):
        naive = (NOW - 30 * HOURS).replace(tzinfo=None)
        self.assertEqual(self.due([make_doc(1, last_reminded_at=naive)]), [1])
        self.assertEqual(self.due([make_doc(1, reported_at=naive)]), [1])

    def test_oldest_first(self):
        docs = [make_doc(1, hours_old=15), make_doc(2, hours_old=40), make_doc(3, hours_old=20)]
        self.assertEqual(self.due(docs), [2, 3, 1])

    def test_reports_stored_without_a_time_use_when_the_bot_first_saw_them(self):
        doc = make_doc(1)
        del doc['reported_at']
        doc['_id'] = SimpleNamespace(generation_time=NOW - 20 * HOURS)  # what mongo's ObjectId offers
        self.assertEqual(reported_at(doc), NOW - 20 * HOURS)
        self.assertEqual(self.due([doc]), [1])


class ActiveHoursTest(unittest.TestCase):
    def test_parsing(self):
        self.assertEqual(parse_active_hours("9-21"), (9, 21))
        self.assertEqual(parse_active_hours("0-24"), (0, 24))

    def test_bad_ranges(self):
        for bad in ("9", "9-9", "a-b", "-3-25", "9-30"):
            with self.assertRaises(ValueError):
                parse_active_hours(bad)

    def test_within_a_day(self):
        at = lambda hour: datetime(2026, 12, 15, hour, 30)  # noqa: E731
        self.assertTrue(in_active_hours(at(9), 9, 21))
        self.assertTrue(in_active_hours(at(20), 9, 21))
        self.assertFalse(in_active_hours(at(21), 9, 21))
        self.assertFalse(in_active_hours(at(3), 9, 21))

    def test_a_range_past_midnight(self):
        at = lambda hour: datetime(2026, 12, 15, hour)  # noqa: E731
        self.assertTrue(in_active_hours(at(23), 22, 6))
        self.assertTrue(in_active_hours(at(2), 22, 6))
        self.assertFalse(in_active_hours(at(12), 22, 6))

    def test_anytime(self):
        self.assertTrue(all(in_active_hours(datetime(2026, 1, 1, hour), 0, 24) for hour in range(24)))

    def test_hours_are_read_in_the_local_timezone(self):
        # 23:30 UTC on a summer day is already after midnight in Dublin
        local = datetime(2026, 7, 1, 23, 30, tzinfo=UTC).astimezone(ZoneInfo('Europe/Dublin'))
        self.assertEqual(local.hour, 0)
        self.assertFalse(in_active_hours(local, 9, 21))


class SummaryDueTest(unittest.TestCase):
    def local(self, hour, day=15):
        return datetime(2026, 12, day, hour, 5)

    def test_due_from_the_summary_hour(self):
        self.assertFalse(summary_due(self.local(8), 9, None))
        self.assertTrue(summary_due(self.local(9), 9, None))
        self.assertTrue(summary_due(self.local(15), 9, "2026-12-14"))

    def test_only_once_a_day(self):
        self.assertFalse(summary_due(self.local(10), 9, "2026-12-15"))

    def test_turned_off(self):
        self.assertFalse(summary_due(self.local(10), None, None))


class FormatTest(unittest.TestCase):
    def test_ages(self):
        self.assertEqual([format_age(timedelta(**kw)) for kw in
                          ({'minutes': 5}, {'minutes': 59}, {'hours': 3}, {'hours': 24}, {'hours': 51})],
                         ['5 min', '59 min', '3 h', '1 d', '2 d 3 h'])

    def test_reminder(self):
        text = format_reminder([make_doc(7, hours_old=14)], NOW, link_for, 12, role_mention='<@&123>')
        self.assertEqual(text, "<@&123> ⏰ 1 report with nobody assigned for over 12 hours:\n"
                               "• #7 (spam) *alice* → *bob*, open for 14 h: <https://example.social/admin/reports/7>")

    def test_one_hour_is_singular(self):
        self.assertIn("for over 1 hour:", format_reminder([make_doc(1)], NOW, link_for, 1))

    def test_reminder_without_a_role_to_ping(self):
        text = format_reminder([make_doc(1), make_doc(2)], NOW, link_for, 0.5)
        self.assertTrue(text.startswith("⏰ 2 reports with nobody assigned for over 0.5 hours:"))

    def test_a_long_list_is_cut_to_stay_under_discords_limit(self):
        text = format_reminder([make_doc(n) for n in range(60)], NOW, link_for, 12, role_mention='<@&123>')
        self.assertLess(len(text), 2000)
        self.assertTrue(text.endswith("…and 45 more"))

    def test_summary(self):
        docs = [make_doc(1, hours_old=30), make_doc(2, hours_old=5, assigned='carol')]
        text = format_summary(docs, NOW, link_for)
        self.assertEqual(text.splitlines()[0], "📋 2 open reports, 1 with nobody assigned:")
        self.assertIn("• #1 (spam)", text.splitlines()[1])
        self.assertTrue(text.splitlines()[2].endswith("(assigned to *carol*)"))

    def test_summary_when_everything_is_assigned(self):
        text = format_summary([make_doc(1, assigned='carol')], NOW, link_for)
        self.assertEqual(text.splitlines()[0], "📋 1 open report, all assigned:")

    def test_reminders_and_summaries_never_ping_anyone_by_accident(self):
        doc = make_doc(1, reporter='@everyone')
        # names come from mastodon, which only allows letters, digits and underscores, and the bot also sends
        # these with mentions turned off
        self.assertNotIn("<@", format_summary([doc], NOW, link_for))


if __name__ == '__main__':
    unittest.main()
