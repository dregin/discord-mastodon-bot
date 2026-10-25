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

async def new_report(channel, report):
    message = await channel.send(f"Report received from *{report['account']['username']}* against *{report['target_account']['username']}*.\nComment: {report['comment']}")
    mongo_trans.insert_one({
        'report_id': report['id'],
        'reporter': report['account']['username'],
        'reportee': report['target_account']['username'],
        'report_comment': report['comment'],
        'action_taken': report['action_taken'],
        'discord_message_id': message.id,
    })

async def report_updated(channel, tracked_report, report):
    original_message = await channel.fetch_message(tracked_report['discord_message_id'])
    thread = original_message.thread
    if thread is None:
        # Thread names are limited to 100 characters
        thread = await original_message.create_thread(name=original_message.content[:100])
    await thread.send("there was an update")
    mongo_trans.update_one({'report_id': tracked_report['report_id']},
                           {'$set': {'action_taken': report['action_taken']}})

@tasks.loop(seconds=10)
async def mastodon_report_updates_loop(channel):
    # Compare the reports from mastodon with those stored in mongo.
    # New reports are posted to discord; changed ones get a message in the report's thread.
    try:
        # Blocking HTTP call, keep it off the event loop
        reports = await asyncio.to_thread(m.admin_reports)
        for report in reports:
            tracked_report = mongo_trans.find_one({'report_id': report['id']})
            if tracked_report is None:
                await new_report(channel, report)
            elif tracked_report['action_taken'] != report['action_taken']:
                await report_updated(channel, tracked_report, report)
    except Exception:
        # An unhandled exception would stop the loop for good
        logging.exception("Failed to process mastodon reports")

bot.run(discord_token)
