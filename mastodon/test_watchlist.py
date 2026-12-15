import unittest

from watchlist import WatchList


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class WatchListTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.loads = 0
        self.users = ['alice']
        self.fail = False

    def load(self):
        self.loads += 1
        if self.fail:
            raise RuntimeError("mongo is down")
        return list(self.users)

    def watch_list(self, ttl=10):
        return WatchList(self.load, ttl, clock=self.clock)

    def test_loads_on_first_use(self):
        self.assertEqual(self.watch_list().get(), {'alice'})
        self.assertEqual(self.loads, 1)

    def test_reuses_the_list_within_the_ttl(self):
        watch_list = self.watch_list()
        watch_list.get()
        self.clock.now += 9.9
        self.users.append('bob')
        self.assertEqual(watch_list.get(), {'alice'})
        self.assertEqual(self.loads, 1)

    def test_reloads_after_the_ttl(self):
        watch_list = self.watch_list()
        watch_list.get()
        self.clock.now += 10
        self.users.append('bob')
        self.assertEqual(watch_list.get(), {'alice', 'bob'})
        self.assertEqual(self.loads, 2)

    def test_keeps_the_last_list_when_a_refresh_fails(self):
        watch_list = self.watch_list()
        watch_list.get()
        self.clock.now += 10
        self.fail = True
        self.assertEqual(watch_list.get(), {'alice'})

    def test_retries_straight_away_after_a_failed_refresh(self):
        watch_list = self.watch_list()
        watch_list.get()
        self.clock.now += 10
        self.fail = True
        watch_list.get()
        self.fail = False
        self.users.append('bob')
        self.assertEqual(watch_list.get(), {'alice', 'bob'})
        self.assertEqual(self.loads, 3)

    def test_empty_when_the_first_load_fails(self):
        self.fail = True
        self.assertEqual(self.watch_list().get(), set())


if __name__ == '__main__':
    unittest.main()
