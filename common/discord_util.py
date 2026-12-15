import logging

import discord


async def send_alert(bot, channel_name, text):
    """Post an alert in a channel. This runs when something is already wrong, so it must never raise."""
    channel = discord.utils.get(bot.get_all_channels(), name=channel_name)
    if channel is None:
        logging.error(f"Could not find alert channel {channel_name}, alert not sent: {text}")
        return False
    try:
        await channel.send(text[:1900])
    except Exception:
        logging.exception("Could not post alert")
        return False
    return True
