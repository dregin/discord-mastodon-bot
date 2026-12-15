import asyncio
import json
import logging

import discord
from discord.ext import commands, tasks
from pymongo.collation import Collation

from common.alerts import OutageTracker
from common.config import ALERT_QUEUE, SNOOPER_QUEUE, env_value
from common.discord_util import send_alert
from common.instance import lookup_local_account
from common.rabbit import RabbitQueue
from core import alert, alert_channel_name, bot, collections, is_manager, mastodon_base_url, snooper_channel_name

watched_users = collections.users
queue = RabbitQueue(SNOOPER_QUEUE)
alert_queue = RabbitQueue(ALERT_QUEUE)

outages = OutageTracker(int(env_value('ALERT_AFTER_FAILURES', '6')))
# More posts than this waiting, for a while, means the snooper can't keep up or has stopped
BACKLOG_LIMIT = int(env_value('SNOOPER_BACKLOG_ALERT', '100'))
SNOOPER_DOWN = "The snooper can't read its queue or post to Discord"
SNOOPER_BEHIND = "The snooper is far behind with watched users' posts"

# pymongo, pika and urllib block, so every call to them from a command or task goes through asyncio.to_thread

@bot.group(invoke_without_command=True, brief="Manage the users whose public posts are forwarded here",
           help="Forwards the public posts of watched local Mastodon users to the snooper channel. "
                "Anyone can use `list`. Adding and removing users is for moderators and admins.")
async def snooper(ctx):
    return


@snooper.command(brief="Start forwarding a local user's public posts",
                 help="Starts forwarding the public posts of a local Mastodon user. The account has to exist on this "
                      "instance. Use the plain username, e.g. `snooper add dregotest`. Moderators and admins only.")
@commands.check(is_manager)
async def add(ctx, username=commands.parameter(description="the local account's username")):
    # Only local accounts show up on the timeline the snooper watches, and the instance knows how they are spelled
    try:
        account = await asyncio.to_thread(lookup_local_account, mastodon_base_url, username)
    except Exception:
        logging.exception(f"Failed to look up {username} on mastodon")
        await ctx.send(f"Could not check {username} on Mastodon right now, try again later.")
        return
    if account is None:
        await ctx.send(f"There is no local account called {username} on {mastodon_base_url}. "
                       "Use the plain username, remote accounts can't be watched.")
        return
    try:
        await asyncio.to_thread(watched_users.update_one, {'username': account}, {'$set': {'username': account}},
                                upsert=True)
    except Exception:
        logging.exception(f"Failed to add {account}")
        await ctx.send(f"Could not add {account}, check the logs.")
        return
    await ctx.send(f"user: {account} added to watch list.")

@snooper.command(brief="Stop forwarding a user's posts",
                 help="Stops forwarding a user's posts, e.g. `snooper remove dregotest`. "
                      "Moderators and admins only.")
@commands.check(is_manager)
async def remove(ctx, username=commands.parameter(description="the username to stop watching")):
    # Usernames aren't case sensitive on mastodon, so don't make the person get the case right
    ignore_case = Collation(locale='en', strength=2)
    try:
        result = await asyncio.to_thread(watched_users.delete_one, {'username': username.lstrip('@')},
                                         collation=ignore_case)
    except Exception:
        logging.exception(f"Failed to remove {username}")
        await ctx.send(f"Could not remove {username}, check the logs.")
        return
    if result.deleted_count:
        await ctx.send(f'Successfully removed {username}')
    else:
        await ctx.send(f'{username} is not on the watch list.')

def find_tracked_usernames():
    return [user['username'] for user in watched_users.find()]

@snooper.command(name='list', brief="Show who is being watched",
                 help="Lists the users whose posts are being forwarded. Anyone can use it.")
async def list_users(ctx):
    try:
        usernames = await asyncio.to_thread(find_tracked_usernames)
    except Exception:
        logging.exception("Failed to list watched users")
        await ctx.send("Could not read the watch list, check the logs.")
        return
    await ctx.send('\n'.join(usernames) if usernames else "No users being tracked.")

async def post_queued_alerts():
    # The service that reads Mastodon can't talk to Discord, so it leaves its alerts in a queue for this bot to post
    try:
        for _ in range(5):
            method_frame, _, body = await asyncio.to_thread(alert_queue.get)
            if method_frame is None:
                return
            try:
                text = json.loads(body)['text']
            except (ValueError, KeyError, TypeError):
                logging.error(f"Dropping unreadable alert: {body}")
                text = None
            if text and discord.utils.get(bot.get_all_channels(), name=alert_channel_name) is None:
                logging.error(f"Could not find alert channel {alert_channel_name}, dropping alert: {text}")
            elif text and not await send_alert(bot, alert_channel_name, text):
                raise RuntimeError("Could not post an alert")  # closing the connection puts it back on the queue
            await asyncio.to_thread(alert_queue.ack, method_frame.delivery_tag)
    except Exception:
        logging.exception("Failed to post queued alerts")
        await asyncio.to_thread(alert_queue.close)

@tasks.loop(seconds=10)
async def mastodon_snooper_loop():
    # Periodically check for any mastodon posts that need to be posted to discord
    if not bot.is_ready():
        return

    await post_queued_alerts()

    discord_channel = discord.utils.get(bot.get_all_channels(), name=snooper_channel_name)
    if discord_channel is None:
        logging.error(f"Could not find channel {snooper_channel_name}")
        return

    waiting = 0
    try:
        logging.debug("Checking RMQ for messages")
        method_frame, header_frame, body = await asyncio.to_thread(queue.get)
        if method_frame:
            logging.info(f"Got a message: {body}")
            try:
                url = json.loads(body)['url']
            except (ValueError, KeyError, TypeError):
                # Redelivering a message we can't read would block the queue for good
                logging.error(f"Dropping unreadable message: {body}")
            else:
                await discord_channel.send(url)
            await asyncio.to_thread(queue.ack, method_frame.delivery_tag)
            waiting = method_frame.message_count  # how many are left behind this one
    except Exception as e:
        # An unhandled exception would stop the loop for good. Reconnect on the next tick,
        # which also puts an unacked message back on the queue so it is sent again.
        logging.exception("Failed to post mastodon message to discord")
        await asyncio.to_thread(queue.close)
        await alert(outages.failure('snooper', f"{type(e).__name__}: {e}"), SNOOPER_DOWN)
        return
    await alert(outages.success('snooper'), SNOOPER_DOWN)
    if waiting > BACKLOG_LIMIT:
        await alert(outages.failure('snooper-behind', f"{waiting} posts waiting"), SNOOPER_BEHIND)
    else:
        await alert(outages.success('snooper-behind'), SNOOPER_BEHIND)
