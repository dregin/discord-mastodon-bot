import asyncio
import logging
import os
from datetime import UTC, datetime

import discord
from discord.ext import commands, tasks

from common import health
from common.alerts import crash_loop, record_start
from common.discord_util import send_alert
from core import alert_channel_name, bot, collections, discord_token, moderation_channel_name
import domain_cmds  # noqa: F401  Each of these registers its commands and tasks on the bot when it is imported
import reports
import snooper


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


# The discord gateway can get stuck after a failed reconnect. If we stay disconnected, exit so docker restarts us.
MAX_NOT_READY_TICKS = 12
not_ready_ticks = 0


@tasks.loop(seconds=10)
async def watchdog():
    global not_ready_ticks
    if bot.is_ready():
        not_ready_ticks = 0
        health.touch()
        return
    not_ready_ticks += 1
    if not_ready_ticks >= MAX_NOT_READY_TICKS:
        logging.error("Disconnected from discord for too long, exiting")
        os._exit(1)


async def setup_hook():
    watchdog.start()

bot.setup_hook = setup_hook


async def check_for_crash_loop():
    # docker restarts a crashing bot without telling anyone, so count the starts and say when it keeps happening
    try:
        starts = await asyncio.to_thread(record_start, collections.state, 'bot')
        if crash_loop(starts, datetime.now(UTC)):
            await send_alert(bot, alert_channel_name, "⚠️ The bot keeps restarting "
                             "(4 starts within 15 minutes). Check its logs.")
    except Exception:
        logging.exception("Could not check for a restart loop")


started = False


@bot.event
async def on_ready():
    # This fires again after every reconnect, so only start what isn't already running
    global started
    logging.info(f"Logged in as {bot.user}")
    if not started:
        started = True
        await check_for_crash_loop()
    if not snooper.mastodon_snooper_loop.is_running():
        snooper.mastodon_snooper_loop.start()
    if not reports.mastodon_report_updates_loop.is_running():
        channel = discord.utils.get(bot.get_all_channels(), name=moderation_channel_name)
        if channel is None:
            logging.error(f"Could not find channel {moderation_channel_name}")
            return
        reports.mastodon_report_updates_loop.start(channel)
        reports.reminders_loop.start(channel)

bot.run(discord_token)
