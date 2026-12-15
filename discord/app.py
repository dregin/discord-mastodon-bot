import discord
import json
import logging
import os
import pika

from discord.ext import commands, tasks
from pymongo import MongoClient

# Load the ENV vars from .env
discord_token = os.environ['DISCORD_TOKEN']
LOG_LEVEL = os.environ.get('LOG_LEVEL', 'INFO').upper()
logging.basicConfig(level=LOG_LEVEL)

snooper_channel_name = os.environ['DISCORD_SNOOPER_CHANNEL_NAME']

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix='!', intents=intents)

mongo_uri = 'mongodb://mongo:27017/'
mongo_client = MongoClient(mongo_uri)
mongo_db = mongo_client.config
mongo_trans = mongo_db.transactions

rmq_url = 'amqp://guest:guest@rabbit/%2f'
rmq_params = pika.URLParameters(rmq_url)
rmq_params.socket_timeout = 5

@bot.group(invoke_without_command=True)
async def snooper(ctx):
    return


@snooper.command()
async def add(ctx, username):
    # TODO: Validate username is actually active on the mastodon instance
    doc = {'purpose': 'user_tracking', 'username': username}
    mongo_trans.update_one(doc, { '$set': doc }, upsert=True)
    await ctx.send(f"user: {username} added to watch list.")

@snooper.command()
async def remove(ctx, username):
    rem_filter = {'username': username}
    try:
        tracked_masto_users = mongo_trans.delete_one(rem_filter)
        await ctx.send(f'Successfully removed {username}')
    except Exception as e:
        logging.error(e)

@snooper.command(name='list')
async def list_users(ctx):
    try:
        doc_filter = {'purpose': 'user_tracking'}
        tracked_masto_users = mongo_trans.find(doc_filter)
        message = '\n'.join([user['username'] for user in tracked_masto_users])
        message = message if message else "No users being tracked."
        await ctx.send(message)
    except Exception as e:
        logging.error(e)

@bot.event
async def on_ready():
    logging.info(f"Snooper logged in as {bot.user}")
    if not mastodon_snooper_loop.is_running():
        mastodon_snooper_loop.start()

# The discord gateway can get stuck after a failed reconnect. If we stay disconnected, exit so docker restarts us.
MAX_NOT_READY_TICKS = 12
not_ready_ticks = 0

@tasks.loop(seconds=10)
async def mastodon_snooper_loop():
    # Periodically check for any mastodon posts that need to be posted to discord
    global not_ready_ticks
    if bot.is_ready():
        not_ready_ticks = 0
    else:
        not_ready_ticks += 1
        if not_ready_ticks >= MAX_NOT_READY_TICKS:
            logging.error("Disconnected from discord for too long, exiting")
            os._exit(1)
        return

    discord_channel = discord.utils.get(bot.get_all_channels(), name=snooper_channel_name)
    if discord_channel is None:
        logging.error(f"Could not find channel {snooper_channel_name}")
        return

    # RabbitMQ setup
    try:
        connection = pika.BlockingConnection(rmq_params)
    except pika.exceptions.AMQPConnectionError:
        return

    try:
        rmq_channel = connection.channel()
        rmq_channel.queue_declare(queue='masto_posts_to_snoop')
        logging.debug("Checking RMQ for messages")
        method_frame, header_frame, body = rmq_channel.basic_get('masto_posts_to_snoop')
        if method_frame:
            logging.debug(body)
            status = json.loads(body)
            logging.info(f"Got a message: {body}")
            await discord_channel.send(status['url'])
            rmq_channel.basic_ack(method_frame.delivery_tag)
    except pika.exceptions.ChannelClosedByBroker:
        pass
    except Exception:
        # An unhandled exception would stop the loop for good
        logging.exception("Failed to post mastodon message to discord")
    finally:
        connection.close()

bot.run(discord_token)
