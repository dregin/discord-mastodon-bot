import asyncio
import discord
import json
import logging
import os

from discord.ext import commands, tasks

from mastodon import Mastodon, MastodonError
from pymongo.collation import Collation
from urllib.parse import urlsplit

from common import health
from common.alerts import OutageTracker, crash_loop, format_event, record_start
from common.config import ALERT_QUEUE, SNOOPER_QUEUE, env_value, open_collections, setup_logging
from common.discord_util import send_alert
from common.instance import lookup_local_account
from common.rabbit import RabbitQueue
from datetime import UTC, datetime
from domains import (DEFAULT_SEVERITY, SEVERITIES, block_domain, covers_own_instance, domain_info, normalize_domain,
                     unblock_domain)

# Load the ENV vars from .env
discord_token = os.environ['DISCORD_TOKEN']
setup_logging()

snooper_channel_name = os.environ['DISCORD_SNOOPER_CHANNEL_NAME']
mastodon_base_url = os.environ['MASTODON_BASE_URL']
# Problems with the bots go here, including the ones other services leave in the alert queue
alert_channel_name = env_value('DISCORD_ALERT_CHANNEL_NAME', snooper_channel_name)

intents = discord.Intents.default()
intents.message_content = True
# The dev environment sets another prefix, so it and the real bot don't both answer the same command
bot = commands.Bot(command_prefix=os.environ.get('COMMAND_PREFIX', '!'), intents=intents,
                   allowed_mentions=discord.AllowedMentions.none())

collections = open_collections()
watched_users = collections.users
queue = RabbitQueue(SNOOPER_QUEUE)
alert_queue = RabbitQueue(ALERT_QUEUE)

outages = OutageTracker(int(env_value('ALERT_AFTER_FAILURES', '6')))
# More posts than this waiting, for a while, means the snooper can't keep up or has stopped
BACKLOG_LIMIT = int(env_value('SNOOPER_BACKLOG_ALERT', '100'))
SNOOPER_DOWN = "The snooper can't read its queue or post to Discord"
SNOOPER_BEHIND = "The snooper is far behind with watched users' posts"

async def alert(event, what):
    if event:
        await send_alert(bot, alert_channel_name, format_event(event, what))

# pymongo, pika and urllib block, so every call to them from a command or task goes through asyncio.to_thread

@bot.group(invoke_without_command=True, brief="Manage the users whose public posts are forwarded here",
           help="Forwards the public posts of watched local Mastodon users to the snooper channel. "
                "Anyone can use `list`. Adding and removing users is for moderators and admins.")
async def snooper(ctx):
    return


# Who may change the watch list: server administrators, and anyone with one of these roles (case-insensitive)
MANAGER_ROLES = {role.strip().lower()
                 for role in os.environ.get('SNOOPER_MANAGER_ROLES', 'admin,moderator').split(',') if role.strip()}

def is_snooper_manager(ctx):
    if ctx.guild is None:
        return False
    if ctx.author.guild_permissions.administrator:
        return True
    return any(role.name.lower() in MANAGER_ROLES for role in ctx.author.roles)

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        return
    if isinstance(error, commands.CheckFailure):
        await ctx.send("Only moderators and admins can use this command.")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"Usage: `{ctx.prefix}{ctx.command.qualified_name} {ctx.command.signature}`")
    else:
        logging.error(f"Error in command {ctx.command}", exc_info=error)

@snooper.command(brief="Start forwarding a local user's public posts",
                 help="Starts forwarding the public posts of a local Mastodon user. The account has to exist on this "
                      "instance. Use the plain username, e.g. `snooper add dregotest`. Moderators and admins only.")
@commands.check(is_snooper_manager)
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
@commands.check(is_snooper_manager)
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

# ---- Domain blocks. These use their own Mastodon token, which is the only one allowed to change blocks.

domain_token = os.environ.get('MASTODON_DOMAIN_TOKEN')
own_host = urlsplit(mastodon_base_url).hostname

def mastodon_client():
    return Mastodon(access_token=domain_token, api_base_url=mastodon_base_url, request_timeout=30)

async def run_domain_command(ctx, action, *args):
    """Runs one of the functions above in a thread, and reports what happened. Mastodon's errors are shown, since
    they say things like a missing scope or an unknown domain, and the token never appears in them."""
    if not domain_token:
        await ctx.send("Domain commands aren't set up: MASTODON_DOMAIN_TOKEN is missing.")
        return
    try:
        message = await asyncio.to_thread(lambda: action(mastodon_client(), *args))
    except MastodonError as e:
        logging.exception("Domain command failed")
        await ctx.send(f"Mastodon refused the request: {e}")
        return
    except Exception:
        logging.exception("Domain command failed")
        await ctx.send("Could not reach Mastodon, check the logs.")
        return
    await ctx.send(message)

@bot.group(invoke_without_command=True, usage="<domain>", brief="Look up, block or unblock a domain",
           help="`domain <domain>` shows what Mastodon has on a domain: whether it is blocked, how, since when and "
                "why. Use `domain block` and `domain unblock` to change the block list. "
                "Moderators and admins only.")
@commands.check(is_snooper_manager)
async def domain(ctx, name=commands.parameter(default=None, description="the domain, e.g. example.com")):
    if name is None:
        await ctx.send(f"`{ctx.prefix}domain <domain>` shows what Mastodon knows about it, "
                       f"`{ctx.prefix}domain block <domain> [{'|'.join(SEVERITIES)}]` blocks it "
                       f"({DEFAULT_SEVERITY} unless you say otherwise), "
                       f"`{ctx.prefix}domain unblock <domain>` unblocks it.")
        return
    name = normalize_domain(name)
    if name is None:
        await ctx.send("That doesn't look like a domain name, give it as `example.com`.")
        return
    await run_domain_command(ctx, domain_info, name)

@domain.command(name='block', usage="<domain> [silence|suspend|noop]", brief="Block a domain",
                help="Adds a domain to the block list, e.g. `domain block example.com`. Subdomains are covered too. "
                     "The default severity is suspend, which stops all federation and removes the domain's accounts' "
                     "data, so it can't be fully undone. silence hides its posts from public timelines and search "
                     "but leaves follows working. noop records the domain without restricting anything. A domain "
                     "that is already blocked is left alone, and the instance's own domain is refused. "
                     "Moderators and admins only.")
@commands.check(is_snooper_manager)
async def domain_block(ctx, name=commands.parameter(description="the domain to block, e.g. example.com"),
                       severity=commands.parameter(default=DEFAULT_SEVERITY,
                                                   description="silence, suspend or noop (default: suspend)")):
    domain_name = normalize_domain(name)
    if domain_name is None:
        await ctx.send("That doesn't look like a domain name, give it as `example.com`.")
        return
    severity = severity.lower()
    if severity not in SEVERITIES:
        await ctx.send(f"The severity has to be one of: {', '.join(SEVERITIES)}.")
        return
    if covers_own_instance(domain_name, own_host):
        await ctx.send(f"Not blocking {domain_name}, that would block {own_host} itself.")
        return
    logging.warning(f"{ctx.author} ({ctx.author.id}) is blocking {domain_name} ({severity})")
    await run_domain_command(ctx, block_domain, domain_name, severity, str(ctx.author))

@domain.command(name='unblock', usage="<domain>", brief="Unblock a domain",
                help="Takes a domain off the block list, e.g. `domain unblock example.com`. Anything a suspend "
                     "already removed doesn't come back. Moderators and admins only.")
@commands.check(is_snooper_manager)
async def domain_unblock(ctx, name=commands.parameter(description="the domain to unblock")):
    domain_name = normalize_domain(name)
    if domain_name is None:
        await ctx.send("That doesn't look like a domain name, give it as `example.com`.")
        return
    logging.warning(f"{ctx.author} ({ctx.author.id}) is unblocking {domain_name}")
    await run_domain_command(ctx, unblock_domain, domain_name)

async def check_for_crash_loop():
    # docker restarts a crashing bot without telling anyone, so count the starts and say when it keeps happening
    try:
        starts = await asyncio.to_thread(record_start, collections.state, 'snooper')
        if crash_loop(starts, datetime.now(UTC)):
            await send_alert(bot, alert_channel_name, "⚠️ The snooper keeps restarting "
                             "(4 starts within 15 minutes). Check its logs.")
    except Exception:
        logging.exception("Could not check for a restart loop")

@bot.event
async def on_ready():
    logging.info(f"Snooper logged in as {bot.user}")
    if not mastodon_snooper_loop.is_running():
        await check_for_crash_loop()
        mastodon_snooper_loop.start()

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

# The discord gateway can get stuck after a failed reconnect. If we stay disconnected, exit so docker restarts us.
MAX_NOT_READY_TICKS = 12
not_ready_ticks = 0

@tasks.loop(seconds=10)
async def mastodon_snooper_loop():
    # Periodically check for any mastodon posts that need to be posted to discord
    global not_ready_ticks
    if bot.is_ready():
        not_ready_ticks = 0
        health.touch()
    else:
        not_ready_ticks += 1
        if not_ready_ticks >= MAX_NOT_READY_TICKS:
            logging.error("Disconnected from discord for too long, exiting")
            os._exit(1)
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

bot.run(discord_token)
