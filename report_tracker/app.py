import asyncio
import logging
import os

from mastodon import Mastodon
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
    }

def describe_changes(old, new):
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
    return changes

async def new_report(channel, report):
    message = await channel.send(f"Report received from *{report['account']['username']}* against *{report['target_account']['username']}*.\nComment: {report['comment']}")
    mongo_trans.insert_one({
        'report_id': report['id'],
        'reporter': report['account']['username'],
        'reportee': report['target_account']['username'],
        'report_comment': report['comment'],
        'action_taken': report['action_taken'],
        'discord_message_id': message.id,
        'state': snapshot(report),
    })

async def report_updated(channel, tracked_report, report):
    new_state = snapshot(report)
    old_state = tracked_report.get('state')
    # Reports stored before state tracking existed just get a baseline
    changes = describe_changes(old_state, new_state) if old_state else []
    if changes:
        original_message = await channel.fetch_message(tracked_report['discord_message_id'])
        thread = original_message.thread
        if thread is None:
            # Thread names are limited to 100 characters
            thread = await original_message.create_thread(name=original_message.content[:100])
        for change in changes:
            await thread.send(change)
    mongo_trans.update_one({'report_id': tracked_report['report_id']},
                           {'$set': {'state': new_state, 'action_taken': new_state['action_taken']}})

@tasks.loop(seconds=10)
async def mastodon_report_updates_loop(channel):
    # Compare the reports from mastodon with those stored in mongo.
    # New reports are posted to discord; changes are posted in the report's thread.
    try:
        # Blocking HTTP calls, keep them off the event loop
        reports = {r['id']: r for r in await asyncio.to_thread(m.admin_reports)}
        # Resolved reports drop out of the list above, so look at any open ones we are tracking individually.
        for tracked in mongo_trans.find({'action_taken': False, 'report_id': {'$nin': list(reports)}}):
            reports[tracked['report_id']] = await asyncio.to_thread(m.admin_report, tracked['report_id'])
        for report in reports.values():
            tracked_report = mongo_trans.find_one({'report_id': report['id']})
            if tracked_report is None:
                await new_report(channel, report)
            elif tracked_report.get('state') != snapshot(report):
                await report_updated(channel, tracked_report, report)
    except Exception:
        # An unhandled exception would stop the loop for good
        logging.exception("Failed to process mastodon reports")

bot.run(discord_token)
