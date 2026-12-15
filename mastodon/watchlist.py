import logging
import time


class WatchList:
    # Every post on the local timeline is checked against the watch list, so don't ask mongo each time
    def __init__(self, load, ttl, clock=time.monotonic):
        self.load = load
        self.ttl = ttl
        self.clock = clock
        self.users = set()
        self.loaded_at = None

    def get(self):
        now = self.clock()
        if self.loaded_at is None or now - self.loaded_at >= self.ttl:
            try:
                self.users = set(self.load())
                self.loaded_at = now
            except Exception as e:
                # Keep using the last known list, and retry on the next post
                logging.error(f"Could not refresh watch list: {e}")
        return self.users
