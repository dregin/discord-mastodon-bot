"""Pure report-tracking logic: no Discord, Mongo or Mastodon calls, so it can be unit tested."""
import re

COMMENT_LIMIT = 1500
DISCORD_LIMIT = 2000
HISTORY_CAP = 40  # how many earlier reports are looked up, so more than this is shown as 40+
# Every version of the bot ended its report messages with a "Link: <instance>/admin/reports/<id>" line
_REPORT_LINK = re.compile(r'(?:^|\n)Link: \S*/admin/reports/(\d+)\s*\Z')


def linked_report_id(text):
    """The report a bot message is about, or None. Only the final line counts, because the report comment
    in the middle of the message is written by whoever filed the report, and can contain anything."""
    match = _REPORT_LINK.search(text or '')
    return int(match.group(1)) if match else None


def report_link(base_url, report_id):
    return f"{base_url.rstrip('/')}/admin/reports/{report_id}"


def snapshot(report):
    # The parts of a report that moderators can change. The API only exposes current state, not history.
    assigned = report.get('assigned_account')
    resolver = report.get('action_taken_by_account')
    return {
        'assigned': assigned['username'] if assigned else None,
        'action_taken': report['action_taken'],
        'action_taken_by': resolver['username'] if resolver else None,
        'category': report['category'],
        'rules': sorted(rule['text'] for rule in report.get('rules', [])),
        'updated_at': report['updated_at'].isoformat(),
    }


def describe_changes(old, new, link):
    changes = []
    if old['assigned'] != new['assigned']:
        if new['assigned']:
            changes.append(f"Assigned to *{new['assigned']}*.")
        else:
            changes.append(f"Unassigned from *{old['assigned']}*.")
    if old['action_taken'] != new['action_taken']:
        if new['action_taken']:
            by = f" by *{new['action_taken_by']}*" if new['action_taken_by'] else ""
            changes.append(f"Resolved{by}.")
        else:
            changes.append("Reopened.")
    elif new['action_taken'] and old['action_taken_by'] != new['action_taken_by']:
        changes.append(f"Resolved by *{new['action_taken_by']}* (was *{old['action_taken_by']}*).")
    if old['category'] != new['category']:
        changes.append(f"Category changed from *{old['category']}* to *{new['category']}*.")
    added = [r for r in new['rules'] if r not in old['rules']]
    removed = [r for r in old['rules'] if r not in new['rules']]
    if added:
        changes.append("Rules added: " + "; ".join(added))
    if removed:
        changes.append("Rules removed: " + "; ".join(removed))
    if not changes and old.get('updated_at') and old['updated_at'] != new['updated_at']:
        # Mastodon touches the report when a moderator adds a note, but the API doesn't expose notes
        changes.append(f"Report updated, for example a moderator note was added. See the report for details: {link}")
    return changes


def _plural(count, noun):
    return f"{count:,} {noun}" + ("" if count == 1 else "s")


def account_age(created_at, now):
    days = max(0, (now - created_at).days)
    if days < 1:
        return "less than a day"
    # Whole calendar months, so an account made on the 16th isn't called 12 months old on the 15th
    months_total = (now.year - created_at.year) * 12 + now.month - created_at.month - (now.day < created_at.day)
    if months_total < 1:
        return _plural(days, "day")
    years, months = divmod(months_total, 12)
    if years < 1:
        return _plural(months, "month")
    return _plural(years, "year") + (f" {_plural(months, 'month')}" if months else "")


def describe_account(account, now):
    """A short description of an account from the details the admin API gives with a report.

    Only things that help judge a report. The email address, IP addresses and the like are left out on purpose,
    because they would end up in a Discord channel.
    """
    profile = account.get('account') or {}

    def figure(name):
        value = account.get(name)
        return profile.get(name) if value is None else value

    domain = account.get('domain')
    parts = [f"remote ({domain})" if domain else "local"]
    if account.get('created_at'):
        parts.append(f"account {account_age(account['created_at'], now)} old")
    if figure('statuses_count') is not None:
        parts.append(_plural(figure('statuses_count'), "post"))
    if figure('followers_count') is not None:
        parts.append(_plural(figure('followers_count'), "follower"))
    role = (account.get('role') or {}).get('name')
    if role:
        parts.append(f"staff: {role}")
    if account.get('bot') or profile.get('bot'):
        parts.append("bot")
    if not domain and account.get('confirmed') is False:
        parts.append("email not confirmed")
    if not domain and account.get('approved') is False:
        parts.append("not approved yet")
    for flag in ('suspended', 'silenced', 'disabled', 'sensitized'):
        if account.get(flag):
            parts.append(flag)
    return ", ".join(parts)


def _count(found, cap):
    return f"{cap}+" if found >= cap else str(found)


def describe_history(counts, what, cap=HISTORY_CAP):
    """Earlier reports, from (open, resolved) counts that leave out the report being described."""
    open_count, resolved_count = counts
    if open_count + resolved_count == 0:
        return f"No earlier reports {what}."
    total = _count(open_count + resolved_count, cap)
    detail = f" ({_count(open_count, cap)} open, {_count(resolved_count, cap)} resolved)"
    return f"{total} earlier report{'' if total == '1' else 's'} {what}{detail}."


def build_context(report, now, target_history=None, reporter_history=None):
    """The lines that say who a report is about and who sent it. Histories are (open, resolved) counts, or None
    when they couldn't be looked up."""
    target = describe_account(report['target_account'], now)
    reporter = describe_account(report['account'], now)
    if target_history is not None:
        target += ". " + describe_history(target_history, "against this account")
    if reporter_history is not None:
        reporter += ". " + describe_history(reporter_history, "from this reporter")
    return {'target': shorten_line(target), 'reporter': shorten_line(reporter)}


def shorten_line(text, limit=300):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def render_message(report_id, reporter, reportee, comment, state, link, context=None):
    # The first line shows the current status of the report so readers don't have to open the thread
    if state['action_taken']:
        by = f" by *{state['action_taken_by']}*" if state['action_taken_by'] else ""
        status = f"✅ **Resolved**{by}"
    elif state['assigned']:
        status = f"🙋 **Open**, assigned to *{state['assigned']}*"
    else:
        status = "🔴 **Open**"
    lines = [status, f"Report #{report_id} ({state['category']}) received from *{reporter}* against *{reportee}*."]
    if context:
        lines.append(f"Reported account: {context['target']}")
        lines.append(f"Reporter: {context['reporter']}")
    # The comment is written by the reporter and can be long, so it gets whatever room is left
    tail = f"\nLink: {link}"
    room = DISCORD_LIMIT - len("\n".join(lines)) - len("\nComment: ") - len(tail)
    comment_text = (comment or "(none)")[:max(0, min(COMMENT_LIMIT, room))] if comment else "(none)"
    lines.append(f"Comment: {comment_text}")
    return "\n".join(lines) + tail
