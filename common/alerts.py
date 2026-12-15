"""Telling people when the bot itself is in trouble. This is all plain logic, so it can be tested without Discord
or a real clock."""
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class Event:
    kind: str  # 'down' or 'recovered'
    key: str
    detail: str
    failures: int
    down_for: float  # seconds


class OutageTracker:
    """Counts failures in a row for each named thing, and says when one has gone down or come back.

    One event is given when a streak of failures reaches the threshold, and one when it ends, so a long outage
    makes two alerts rather than one every few seconds.
    """

    def __init__(self, threshold=6, clock=time.monotonic):
        self.threshold = max(1, threshold)
        self.clock = clock
        self._streaks = {}

    def failure(self, key, detail=''):
        streak = self._streaks.setdefault(key, {'failures': 0, 'since': self.clock(), 'alerted': False})
        streak['failures'] += 1
        streak['detail'] = detail
        if streak['failures'] >= self.threshold and not streak['alerted']:
            streak['alerted'] = True
            return Event('down', key, detail, streak['failures'], self.clock() - streak['since'])
        return None

    def success(self, key):
        streak = self._streaks.pop(key, None)
        if streak and streak['alerted']:
            return Event('recovered', key, streak['detail'], streak['failures'], self.clock() - streak['since'])
        return None


def shorten(text, limit=300):
    text = re.sub(r'\s+', ' ', str(text)).strip()
    return text if len(text) <= limit else text[:limit - 1] + '…'


def format_duration(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h" if hours else f"{days} d"


def format_event(event, what):
    """The message for an event. `what` says what is wrong, like "The report tracker can't reach Mastodon"."""
    if event.kind == 'down':
        text = f"⚠️ {what}. It has failed {event.failures} times in a row."
        if event.detail:
            text += f" Last error: {shorten(event.detail)}"
        return text
    return f"✅ Working again: {what}. It was down for {format_duration(event.down_for)}."


def crash_loop(starts, now, window=timedelta(minutes=15), limit=4):
    """Whether this start is the one that shows a service keeps dying: the `limit`th within the window. It is only
    true for that one, so a service stuck restarting gives one alert rather than one on every restart."""
    return sum(1 for started in starts if now - started <= window) == limit


def as_utc(moment):
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def record_start(state, service, now=None, keep=10):
    """Remember that a service just started, and return its recent start times (oldest first)."""
    from pymongo import ReturnDocument

    now = now or datetime.now(UTC)
    doc = state.find_one_and_update({'_id': f'starts:{service}'},
                                    {'$push': {'times': {'$each': [now], '$slice': -keep}}},
                                    upsert=True, return_document=ReturnDocument.AFTER)
    return [as_utc(started) for started in doc['times']]
