import asyncio
import logging
import os

from mastodon import Mastodon, MastodonNotFoundError
import discord
from discord.ext import commands, tasks

from common import health
from common.config import open_collections, setup_logging
from logic import describe_changes, linked_report_id, render_message, report_link, snapshot

setup_logging()

# mastodon setup
mastodon_base_url = os.environ['MASTODON_BASE_URL'] # https://mastodon.ie
mastodon_report_tracker_token = os.environ['MASTODON_REPORT_TRACKER_TOKEN']
m = Mastodon(access_token = mastodon_report_tracker_token, api_base_url = mastodon_base_url)

# mongo setup
_, reports_collection = open_collections()

# discord setup
discord_token = os.environ['DISCORD_TOKEN']
moderation_channel_name = os.environ['DISCORD_MODERATION_CHANNEL_NAME']
intents = discord.Intents.default()
intents.message_content = True
# Report comments are written by whoever filed the report, so never let a message ping anyone
bot = commands.Bot(command_prefix='!', intents=intents, allowed_mentions=discord.AllowedMentions.none())

@bot.event
async def on_ready():
    logging.info(f"Mastodon Report Tracker logged in as {bot.user}")
    if mastodon_report_updates_loop.is_running():
        # on_ready fires again after a reconnect
        return
    channel = discord.utils.get(bot.get_all_channels(), name=moderation_channel_name)
    if channel is None:
        logging.error(f"Could not find channel {moderation_channel_name}")
        return
    mastodon_report_updates_loop.start(channel)

class HistoryIndex:
    # Reports posted by an older version of the bot were never stored in mongo, but their discord messages
    # link to the report (https://<instance>/admin/reports/<id>). So is a message that was sent just before
    # a failed write to mongo. Look for those messages, reading each message in the channel only once.
    FIRST_SCAN_LIMIT = 500

    def __init__(self):
        self.messages = {}  # report id -> the message linking to it
        self.last_id = None  # newest message read so far

    async def find(self, channel, report_ids):
        if self.last_id is None:
            history = channel.history(limit=self.FIRST_SCAN_LIMIT)
        else:
            history = channel.history(limit=None, after=discord.Object(self.last_id), oldest_first=True)
        newest = self.last_id or 0
        async for message in history:
            newest = max(newest, message.id)
            # Anyone can type in the channel, so only believe the bot, or the webhook an older version posted with
            if message.author != bot.user and message.webhook_id is None:
                continue
            report_id = linked_report_id(message.content)
            if report_id is not None:
                self.messages.setdefault(report_id, message)
        self.last_id = newest or None
        return {report_id: self.messages[report_id] for report_id in report_ids if report_id in self.messages}

    def forget(self, report_id):
        self.messages.pop(report_id, None)

history_index = HistoryIndex()

# Bump when render_message changes so existing messages get rewritten
MESSAGE_VERSION = 3

def link_for(report_id):
    return report_link(mastodon_base_url, report_id)

def render(report_id, reporter, reportee, comment, state):
    return render_message(report_id, reporter, reportee, comment, state, link_for(report_id))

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
        message = await channel.send(render(report_id, reporter, reportee, report['comment'], state))
    await asyncio.to_thread(reports_collection.insert_one, {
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
        await message.edit(content=render(report_id, tracked_report['reporter'], tracked_report['reportee'],
                                                  tracked_report['report_comment'], state))
    except (discord.NotFound, discord.Forbidden):
        # Deleted, in another channel, or posted by an older version of the bot
        logging.info(f"Can't refresh message for report {report_id}")
    await asyncio.to_thread(reports_collection.update_one, {'report_id': report_id},
                            {'$set': {'message_version': MESSAGE_VERSION}})

async def report_updated(channel, tracked_report, report):
    report_id = tracked_report['report_id']
    new_state = snapshot(report)
    old_state = tracked_report.get('state')
    # Reports stored before state tracking existed just get a baseline
    changes = describe_changes(old_state, new_state, link_for(report_id)) if old_state else []
    status_changed = old_state is not None and any(
        old_state.get(k) != new_state[k] for k in ('assigned', 'action_taken', 'action_taken_by'))
    if changes or old_state is None or status_changed:
        try:
            original_message = await channel.fetch_message(tracked_report['discord_message_id'])
        except discord.NotFound:
            # The message was deleted, so there's nothing to update. Record the state so we don't retry forever.
            logging.warning(f"Discord message for report {report_id} no longer exists")
            await asyncio.to_thread(reports_collection.update_one, {'report_id': report_id},
                                    {'$set': {'state': new_state, 'action_taken': new_state['action_taken']}})
            return
        # Keep the status at the top of the original message up to date
        try:
            await original_message.edit(content=render(
                report_id, tracked_report['reporter'], tracked_report['reportee'],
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
    await asyncio.to_thread(reports_collection.update_one, {'report_id': report_id},
                            {'$set': {'state': new_state, 'action_taken': new_state['action_taken'],
                                      'message_version': MESSAGE_VERSION}})

# pymongo blocks, so these run in a thread
def find_open_tracked(fetched_ids):
    # Resolved reports drop out of the list from mastodon, so these are the open ones we have to look up one by one
    return list(reports_collection.find({'action_taken': False, 'missing': {'$ne': True},
                                  'report_id': {'$type': 'number', '$nin': fetched_ids}}))

def find_tracked(report_ids):
    return {t['report_id']: t for t in reports_collection.find({'report_id': {'$in': report_ids}})}

@tasks.loop(seconds=10)
async def mastodon_report_updates_loop(channel):
    # Compare the reports from mastodon with those stored in mongo.
    # New reports are posted to discord; changes are posted in the report's thread.
    try:
        # Mastodon.py returns ids as strings, mongo stores them as ints
        # Blocking HTTP calls, keep them off the event loop
        reports = {int(r['id']): r for r in await asyncio.to_thread(m.admin_reports)}
        # Resolved reports drop out of the list above, so look at any open ones we are tracking individually.
        for tracked in await asyncio.to_thread(find_open_tracked, list(reports)):
            try:
                reports[tracked['report_id']] = await asyncio.to_thread(m.admin_report, tracked['report_id'])
            except MastodonNotFoundError:
                # The report no longer exists on the instance, stop tracking it
                logging.warning(f"Report {tracked['report_id']} not found on mastodon, no longer tracking")
                await asyncio.to_thread(reports_collection.update_one, {'report_id': tracked['report_id']},
                                        {'$set': {'missing': True}})
        tracked_reports = await asyncio.to_thread(find_tracked, list(reports))
        untracked = {r for r, report in reports.items() if r not in tracked_reports and not report['action_taken']}
        existing_messages = await history_index.find(channel, untracked) if untracked else {}
        health.touch()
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
                    history_index.forget(report_id)
            elif tracked_report.get('message_version') != MESSAGE_VERSION:
                await refresh_message(channel, tracked_report, snapshot(report))
            elif tracked_report.get('state') != snapshot(report):
                await report_updated(channel, tracked_report, report)
        except Exception:
            logging.exception(f"Failed to process report {report_id}")

bot.run(discord_token)
