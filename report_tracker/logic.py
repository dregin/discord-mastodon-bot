"""Pure report-tracking logic: no Discord, Mongo or Mastodon calls, so it can be unit tested."""
import re

COMMENT_LIMIT = 1500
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


def render_message(report_id, reporter, reportee, comment, state, link):
    # The first line shows the current status of the report so readers don't have to open the thread
    if state['action_taken']:
        by = f" by *{state['action_taken_by']}*" if state['action_taken_by'] else ""
        status = f"✅ **Resolved**{by}"
    elif state['assigned']:
        status = f"🙋 **Open**, assigned to *{state['assigned']}*"
    else:
        status = "🔴 **Open**"
    return (f"{status}\n"
            f"Report #{report_id} ({state['category']}) received from *{reporter}* against *{reportee}*.\n"
            f"Comment: {comment[:COMMENT_LIMIT] if comment else '(none)'}\n"
            f"Link: {link}")
