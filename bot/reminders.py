"""Working out which reports need a nudge, and what to say. Pure logic: no Discord, Mongo or clock."""
from datetime import UTC

MAX_LISTED = 15  # a message has to stay under Discord's limit, so a long list is cut off


def as_utc(moment):
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def reported_at(doc):
    # Older reports weren't stored with the time they were filed, so use when the bot first saw them
    return as_utc(doc.get('reported_at') or doc['_id'].generation_time)


def is_unassigned_and_open(doc):
    return (not doc.get('action_taken') and not doc.get('missing')
            and not (doc.get('state') or {}).get('assigned'))


def due_reminders(docs, now, stale_after, repeat_after):
    """Open reports that nobody has picked up for `stale_after`, and that haven't been mentioned for `repeat_after`.
    Oldest first."""
    due = []
    for doc in docs:
        if not is_unassigned_and_open(doc) or now - reported_at(doc) < stale_after:
            continue
        last = doc.get('last_reminded_at')
        if last is None or now - as_utc(last) >= repeat_after:
            due.append(doc)
    return sorted(due, key=reported_at)


def parse_active_hours(text):
    """'9-21' gives (9, 21): reminders are only sent from 9:00 until 21:00. '0-24' means any time."""
    start, end = (int(part) for part in text.split('-'))
    if not (0 <= start <= 24 and 0 <= end <= 24) or start == end:
        raise ValueError(f"Not a range of hours: {text!r}")
    return start, end


def in_active_hours(local_now, start, end):
    if start < end:
        return start <= local_now.hour < end
    return local_now.hour >= start or local_now.hour < end  # a range that runs past midnight


def summary_due(local_now, summary_hour, last_summary_date):
    """Whether today's summary is still to be sent. `summary_hour` is None when summaries are turned off."""
    return (summary_hour is not None and local_now.hour >= summary_hour
            and last_summary_date != local_now.date().isoformat())


def format_age(delta):
    minutes = max(0, int(delta.total_seconds() // 60))
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h" if hours else f"{days} d"


def _line(doc, now, link_for):
    state = doc.get('state') or {}
    who = f"*{doc.get('reporter', '?')}* → *{doc.get('reportee', '?')}*"
    return (f"• #{doc['report_id']} ({state.get('category', '?')}) {who}, "
            f"open for {format_age(now - reported_at(doc))}: <{link_for(doc['report_id'])}>")


def _list(docs, now, link_for):
    lines = [_line(doc, now, link_for) for doc in docs[:MAX_LISTED]]
    if len(docs) > MAX_LISTED:
        lines.append(f"…and {len(docs) - MAX_LISTED} more")
    return lines


def format_reminder(docs, now, link_for, stale_hours, role_mention=None):
    count = len(docs)
    head = (f"{role_mention + ' ' if role_mention else ''}⏰ {count} report{'' if count == 1 else 's'} "
            f"with nobody assigned for over {stale_hours:g} {'hour' if stale_hours == 1 else 'hours'}:")
    return "\n".join([head] + _list(docs, now, link_for))


def format_summary(docs, now, link_for):
    """The morning list of everything still open, oldest first."""
    docs = sorted(docs, key=reported_at)
    unassigned = sum(1 for doc in docs if is_unassigned_and_open(doc))
    head = f"📋 {len(docs)} open report{'' if len(docs) == 1 else 's'}"
    head += f", {unassigned} with nobody assigned:" if unassigned else ", all assigned:"
    lines = []
    for doc in docs[:MAX_LISTED]:
        assigned = (doc.get('state') or {}).get('assigned')
        lines.append(_line(doc, now, link_for) + (f" (assigned to *{assigned}*)" if assigned else ""))
    if len(docs) > MAX_LISTED:
        lines.append(f"…and {len(docs) - MAX_LISTED} more")
    return "\n".join([head] + lines)

