import unittest
from datetime import UTC, datetime, timedelta

from common.alerts import OutageTracker, crash_loop, format_duration, format_event, shorten


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class OutageTrackerTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.tracker = OutageTracker(threshold=3, clock=self.clock)

    def test_no_event_below_the_threshold(self):
        self.assertIsNone(self.tracker.failure('mastodon', 'boom'))
        self.assertIsNone(self.tracker.failure('mastodon', 'boom'))

    def test_one_down_event_when_the_threshold_is_reached(self):
        self.tracker.failure('mastodon', 'a')
        self.tracker.failure('mastodon', 'b')
        event = self.tracker.failure('mastodon', 'c')
        self.assertEqual((event.kind, event.key, event.detail, event.failures), ('down', 'mastodon', 'c', 3))

    def test_a_long_outage_alerts_only_once(self):
        events = [self.tracker.failure('mastodon', 'x') for _ in range(20)]
        self.assertEqual(sum(1 for e in events if e), 1)

    def test_recovery_after_an_alert(self):
        for _ in range(3):
            self.tracker.failure('mastodon', 'x')
        self.clock.now += 125
        event = self.tracker.success('mastodon')
        self.assertEqual((event.kind, event.failures, event.down_for), ('recovered', 3, 125))

    def test_no_recovery_event_when_there_was_no_alert(self):
        self.tracker.failure('mastodon', 'x')
        self.assertIsNone(self.tracker.success('mastodon'))
        self.assertIsNone(self.tracker.success('never-failed'))

    def test_a_success_resets_the_streak(self):
        self.tracker.failure('mastodon', 'x')
        self.tracker.failure('mastodon', 'x')
        self.tracker.success('mastodon')
        self.assertIsNone(self.tracker.failure('mastodon', 'x'))
        self.assertIsNone(self.tracker.failure('mastodon', 'x'))
        self.assertIsNotNone(self.tracker.failure('mastodon', 'x'))

    def test_alerts_again_after_a_recovery(self):
        for _ in range(3):
            self.tracker.failure('mastodon', 'x')
        self.tracker.success('mastodon')
        events = [self.tracker.failure('mastodon', 'x') for _ in range(3)]
        self.assertEqual(sum(1 for e in events if e), 1)

    def test_keys_are_independent(self):
        for _ in range(3):
            self.tracker.failure('a', 'x')
        self.assertIsNone(self.tracker.failure('b', 'x'))
        self.assertIsNone(self.tracker.success('b'))

    def test_a_threshold_of_zero_still_needs_one_failure(self):
        self.assertEqual(OutageTracker(threshold=0).failure('a', 'x').failures, 1)


class FormatTest(unittest.TestCase):
    def test_durations(self):
        self.assertEqual([format_duration(s) for s in (5, 59, 60, 125, 3600, 3725, 90000, 172800)],
                         ['5 s', '59 s', '1 min', '2 min', '1 h', '1 h 2 min', '1 d 1 h', '2 d'])

    def test_down_message(self):
        event = OutageTracker(1).failure('k', 'ConnectionError: refused')
        text = format_event(event, "The report tracker can't reach Mastodon")
        self.assertEqual(text, "⚠️ The report tracker can't reach Mastodon. It has failed 1 times in a row."
                               " Last error: ConnectionError: refused")

    def test_down_message_without_detail(self):
        self.assertNotIn("Last error", format_event(OutageTracker(1).failure('k'), "Something"))

    def test_recovered_message(self):
        tracker = OutageTracker(1, clock=FakeClock())
        tracker.failure('k', 'x')
        self.assertEqual(format_event(tracker.success('k'), "Something"),
                         "✅ Working again: Something. It was down for 0 s.")

    def test_long_errors_are_cut_and_tidied(self):
        self.assertEqual(shorten("a\n  b\t c"), "a b c")
        self.assertEqual(len(shorten("x" * 1000)), 300)
        self.assertTrue(shorten("x" * 1000).endswith("…"))


class CrashLoopTest(unittest.TestCase):
    NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    def starts(self, *minutes_ago):
        return [self.NOW - timedelta(minutes=m) for m in minutes_ago]

    def test_a_few_restarts_are_normal(self):
        self.assertFalse(crash_loop(self.starts(30, 10, 1), self.NOW))

    def test_the_start_that_makes_it_a_loop(self):
        self.assertTrue(crash_loop(self.starts(14, 9, 4, 0), self.NOW))

    def test_later_restarts_in_the_same_loop_dont_alert_again(self):
        self.assertFalse(crash_loop(self.starts(14, 9, 4, 2, 0), self.NOW))

    def test_old_restarts_dont_count(self):
        self.assertFalse(crash_loop(self.starts(300, 200, 100, 0), self.NOW))


if __name__ == '__main__':
    unittest.main()
