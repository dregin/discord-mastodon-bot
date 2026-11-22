import asyncio
import logging
import os
import re

from mastodon import Mastodon, MastodonNotFoundError
from pymongo import MongoClient
import discord
from discord.ext import commands, tasks

LOG_LEVEL = os.environ.get('LOG_LEVEL', 'INFO').upper()
logging.basicConfig(level=LOG_LEVEL)

# mastodon setup
mastodon_base_url = os.environ['MASTODON_BASE_URL'] # https://mastodon.ie
mastodon_report_tracker_token = os.environ['MASTODON_REPORT_TRACKER_TOKEN']
m = Mastodon(access_token = mastodon_report_tracker_token, api_base_url = mastodon_base_url)

# mongo setup
mongo_uri = 'mongodb://mongo:27017/'
mongo_client = MongoClient(mongo_uri)
mongo_db = mongo_client.config
mongo_trans = mongo_db.transactions

# discord setup
discord_token = os.environ['DISCORD_TOKEN']
moderation_channel_name = os.environ['DISCORD_MODERATION_CHANNEL_NAME']
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix='!', intents=intents)

@bot.event
async def on_ready():
    print(f"Mastodon Report Tracker as {bot.user}")
    if mastodon_report_updates_loop.is_running():
        # on_ready fires again after a reconnect
        return
    channel = discord.utils.get(bot.get_all_channels(), name=moderation_channel_name)
    if channel is None:
        logging.error(f"Could not find channel {moderation_channel_name}")
        return
    mastodon_report_updates_loop.start(channel)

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

async def find_existing_messages(channel, report_ids):
    # Reports posted by an older version of the bot were never stored in mongo,
    # but their discord messages end with a link like https://<instance>/admin/reports/<id>
    found = {}
    async for message in channel.history(limit=500):
        for match in re.finditer(r'/admin/reports/(\d+)', message.content):
            report_id = int(match.group(1))
            if report_id in report_ids and report_id not in found:
                found[report_id] = message
    return found

# Bump when render_message changes so existing messages get rewritten
MESSAGE_VERSION = 3

def report_link(report_id):
    return f"{mastodon_base_url.rstrip('/')}/admin/reports/{report_id}"

def render_message(report_id, reporter, reportee, comment, state):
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
            f"Comment: {comment[:1500] if comment else '(none)'}\n"
            f"Link: {report_link(report_id)}")

async def new_report(channel, report, existing_message=None):
    report_id = int(report['id'])
    reporter = report['account']['username']
    reportee = report['target_account']['username']
    state = snapshot(report)
    if existing_message:
        # Start from an open, unassigned baseline so the current state gets posted in the thread
        message = existing_message
        state.update({'assigned': None, 'action_taken': False, 'action_taken_by': None})
    else:
        message = await channel.send(render_message(report_id, reporter, reportee, report['comment'], state))
    mongo_trans.insert_one({
        'report_id': report_id,
        'reporter': reporter,
        'reportee': reportee,
        'report_comment': report['comment'],
        'action_taken': state['action_taken'],
        'discord_message_id': message.id,
        'message_version': MESSAGE_VERSION,
        'state': state,
    })

async def refresh_message(channel, tracked_report, state):
    # Rewrite a message posted in an older format, e.g. to add the link to the report
    report_id = tracked_report['report_id']
    try:
        message = await channel.fetch_message(tracked_report['discord_message_id'])
        await message.edit(content=render_message(report_id, tracked_report['reporter'], tracked_report['reportee'],
                                                  tracked_report['report_comment'], state))
    except (discord.NotFound, discord.Forbidden):
        # Deleted, in another channel, or posted by an older version of the bot
        logging.info(f"Can't refresh message for report {report_id}")
    mongo_trans.update_one({'report_id': report_id}, {'$set': {'message_version': MESSAGE_VERSION}})

async def report_updated(channel, tracked_report, report):
    report_id = tracked_report['report_id']
    new_state = snapshot(report)
    old_state = tracked_report.get('state')
    # Reports stored before state tracking existed just get a baseline
    changes = describe_changes(old_state, new_state, report_link(report_id)) if old_state else []
    if changes or old_state is None or any(old_state.get(k) != new_state[k] for k in ('assigned', 'action_taken', 'action_taken_by')):
        try:
            original_message = await channel.fetch_message(tracked_report['discord_message_id'])
        except discord.NotFound:
            # The message was deleted, so there's nothing to update. Record the state so we don't retry forever.
            logging.warning(f"Discord message for report {report_id} no longer exists")
            mongo_trans.update_one({'report_id': report_id}, {'$set': {'state': new_state, 'action_taken': new_state['action_taken']}})
            return
        # Keep the status at the top of the original message up to date
        try:
            await original_message.edit(content=render_message(report_id, tracked_report['reporter'], tracked_report['reportee'],
                                                               tracked_report['report_comment'], new_state))
        except discord.Forbidden:
            # Messages posted by an older version of the bot can't be edited
            logging.info(f"Can't edit message for report {report_id}")
        if changes:
            thread = original_message.thread
            if thread is None:
                # Thread names are limited to 100 characters
                thread = await original_message.create_thread(
                    name=f"Report {report_id}: {tracked_report['reporter']} vs {tracked_report['reportee']}"[:100])
            for change in changes:
                await thread.send(change)
    mongo_trans.update_one({'report_id': report_id},
                           {'$set': {'state': new_state, 'action_taken': new_state['action_taken'],
                                     'message_version': MESSAGE_VERSION}})

@tasks.loop(seconds=10)
async def mastodon_report_updates_loop(channel):
    # Compare the reports from mastodon with those stored in mongo.
    # New reports are posted to discord; changes are posted in the report's thread.
    try:
        # Mastodon.py returns ids as strings, mongo stores them as ints
        # Blocking HTTP calls, keep them off the event loop
        reports = {int(r['id']): r for r in await asyncio.to_thread(m.admin_reports)}
        # Resolved reports drop out of the list above, so look at any open ones we are tracking individually.
        open_tracked = mongo_trans.find({'action_taken': False, 'missing': {'$ne': True},
                                         'report_id': {'$type': 'number', '$nin': list(reports)}})
        for tracked in open_tracked:
            try:
                reports[tracked['report_id']] = await asyncio.to_thread(m.admin_report, tracked['report_id'])
            except MastodonNotFoundError:
                # The report no longer exists on the instance, stop tracking it
                logging.warning(f"Report {tracked['report_id']} not found on mastodon, no longer tracking")
                mongo_trans.update_one({'report_id': tracked['report_id']}, {'$set': {'missing': True}})
        tracked_reports = {t['report_id']: t for t in mongo_trans.find({'report_id': {'$in': list(reports)}})}
        untracked = {r for r, report in reports.items() if r not in tracked_reports and not report['action_taken']}
        existing_messages = await find_existing_messages(channel, untracked) if untracked else {}
    except Exception:
        # An unhandled exception would stop the loop for good
        logging.exception("Failed to fetch mastodon reports")
        return

    for report_id, report in reports.items():
        # One failing report must not stop the others from being processed
        try:
            tracked_report = tracked_reports.get(report_id)
            if tracked_report is None:
                # Never announce reports that were already resolved before we saw them
                if not report['action_taken']:
                    await new_report(channel, report, existing_messages.get(report_id))
            elif tracked_report.get('message_version') != MESSAGE_VERSION:
                await refresh_message(channel, tracked_report, snapshot(report))
            elif tracked_report.get('state') != snapshot(report):
                await report_updated(channel, tracked_report, report)
        except Exception:
            logging.exception(f"Failed to process report {report_id}")

bot.run(discord_token)
