import asyncio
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

QUEUE = 'masto_posts_to_snoop'
TRACKING = 'user_tracking'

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

# pymongo and pika block, so every call to them from a command or task goes through asyncio.to_thread

@bot.group(invoke_without_command=True)
async def snooper(ctx):
    return


@snooper.command()
async def add(ctx, username):
    # TODO: Validate username is actually active on the mastodon instance
    doc = {'purpose': TRACKING, 'username': username}
    try:
        await asyncio.to_thread(mongo_trans.update_one, doc, {'$set': doc}, upsert=True)
    except Exception:
        logging.exception(f"Failed to add {username}")
        await ctx.send(f"Could not add {username}, check the logs.")
        return
    await ctx.send(f"user: {username} added to watch list.")

@snooper.command()
async def remove(ctx, username):
    # Only remove watch list entries, the collection holds other kinds of document too
    rem_filter = {'purpose': TRACKING, 'username': username}
    try:
        result = await asyncio.to_thread(mongo_trans.delete_one, rem_filter)
    except Exception:
        logging.exception(f"Failed to remove {username}")
        await ctx.send(f"Could not remove {username}, check the logs.")
        return
    if result.deleted_count:
        await ctx.send(f'Successfully removed {username}')
    else:
        await ctx.send(f'{username} is not on the watch list.')

def find_tracked_usernames():
    return [user['username'] for user in mongo_trans.find({'purpose': TRACKING})]

@snooper.command(name='list')
async def list_users(ctx):
    try:
        usernames = await asyncio.to_thread(find_tracked_usernames)
    except Exception:
        logging.exception("Failed to list watched users")
        await ctx.send("Could not read the watch list, check the logs.")
        return
    await ctx.send('\n'.join(usernames) if usernames else "No users being tracked.")

class Queue:
    # Keeps one rabbitmq connection open between polls. Only used from the polling loop, one call at a time.
    def __init__(self):
        self.connection = None
        self.channel = None

    def get(self):
        if self.channel is None or self.channel.is_closed:
            self.close()
            self.connection = pika.BlockingConnection(rmq_params)
            self.channel = self.connection.channel()
            self.channel.queue_declare(queue=QUEUE)
        return self.channel.basic_get(QUEUE)

    def ack(self, delivery_tag):
        self.channel.basic_ack(delivery_tag)

    def close(self):
        # Closing the connection also puts any unacked message back on the queue
        try:
            if self.connection is not None and self.connection.is_open:
                self.connection.close()
        except Exception:
            pass
        self.connection = None
        self.channel = None

queue = Queue()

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
    except Exception:
        # An unhandled exception would stop the loop for good. Reconnect on the next tick,
        # which also puts an unacked message back on the queue so it is sent again.
        logging.exception("Failed to post mastodon message to discord")
        await asyncio.to_thread(queue.close)

bot.run(discord_token)
