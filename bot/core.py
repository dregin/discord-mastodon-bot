"""What every part of the bot shares: the Discord connection, the database, alerts and who may run commands."""
import os

import discord
from discord.ext import commands

from common.alerts import format_event
from common.config import env_value, open_collections, setup_logging
from common.discord_util import send_alert

setup_logging()

discord_token = os.environ['DISCORD_TOKEN']
mastodon_base_url = os.environ['MASTODON_BASE_URL']  # https://mastodon.ie
moderation_channel_name = os.environ['DISCORD_MODERATION_CHANNEL_NAME']
snooper_channel_name = os.environ['DISCORD_SNOOPER_CHANNEL_NAME']
# Problems with the bot itself go here, including the ones the Mastodon reader leaves in the alert queue
alert_channel_name = env_value('DISCORD_ALERT_CHANNEL_NAME', moderation_channel_name)

intents = discord.Intents.default()
intents.message_content = True
# Report comments are written by whoever filed the report, so never let a message ping anyone.
# The dev environment sets another prefix, so it and the real bot don't both answer the same command.
bot = commands.Bot(command_prefix=os.environ.get('COMMAND_PREFIX', '!'), intents=intents,
                   allowed_mentions=discord.AllowedMentions.none())

collections = open_collections()


async def alert(event, what):
    if event:
        await send_alert(bot, alert_channel_name, format_event(event, what))


# Who may change the watch list or the domain blocks: server administrators, and anyone with one of these roles
# (case-insensitive)
MANAGER_ROLES = {role.strip().lower()
                 for role in os.environ.get('SNOOPER_MANAGER_ROLES', 'admin,moderator').split(',') if role.strip()}


def is_manager(ctx):
    if ctx.guild is None:
        return False
    if ctx.author.guild_permissions.administrator:
        return True
    return any(role.name.lower() in MANAGER_ROLES for role in ctx.author.roles)
