import json
import logging
import os
import pika
import time

from mastodon import Mastodon, MastodonNetworkError, StreamListener
from pymongo import MongoClient

# Load the ENV vars from .env
mastodon_base_url = os.environ['MASTODON_BASE_URL'] # https://mastodon.ie
mastodon_access_token = os.environ['MASTODON_ACCESS_TOKEN']
LOG_LEVEL = os.environ.get('LOG_LEVEL', 'INFO').upper()
logging.basicConfig(level=LOG_LEVEL)

QUEUE = 'masto_posts_to_snoop'
# How long the list of watched users is reused before asking mongo again
WATCH_LIST_TTL = 10

rmq_url = 'amqp://guest:guest@rabbit/%2f'
rmq_params = pika.URLParameters(rmq_url)
rmq_params.socket_timeout = 5

m = Mastodon(access_token = mastodon_access_token, api_base_url = mastodon_base_url)

mongo_uri = 'mongodb://mongo:27017/'
mongo_client = MongoClient(mongo_uri)
mongo_db = mongo_client.config
mongo_trans = mongo_db.transactions

def load_tracked_users():
    return {user['username'] for user in mongo_trans.find({'purpose': 'user_tracking'})}

class WatchList:
    # Every post on the local timeline is checked against the watch list, so don't query mongo each time
    def __init__(self, ttl):
        self.ttl = ttl
        self.users = set()
        self.loaded_at = None

    def get(self):
        now = time.monotonic()
        if self.loaded_at is None or now - self.loaded_at >= self.ttl:
            try:
                self.users = load_tracked_users()
                self.loaded_at = now
            except Exception as e:
                # Keep using the last known list, and retry on the next post
                logging.error(f"Could not refresh watch list: {e}")
        return self.users

class Publisher:
    # Keeps one rabbitmq connection open and reconnects when it has been dropped
    def __init__(self):
        self.connection = None
        self.channel = None

    def _connect(self):
        self.close()
        self.connection = pika.BlockingConnection(rmq_params)
        self.channel = self.connection.channel()
        self.channel.queue_declare(queue=QUEUE)

    def close(self):
        try:
            if self.connection is not None and self.connection.is_open:
                self.connection.close()
        except Exception:
            pass
        self.connection = None
        self.channel = None

    def publish(self, payload):
        body = json.dumps(payload)
        # The connection may have been closed while idle, so reconnect and try once more
        for attempt in (1, 2):
            try:
                if self.channel is None or self.channel.is_closed:
                    self._connect()
                self.channel.basic_publish(exchange='', routing_key=QUEUE, body=body)
                return
            except Exception:
                self.close()
                if attempt == 2:
                    raise

watch_list = WatchList(WATCH_LIST_TTL)
publisher = Publisher()

for user in sorted(watch_list.get()):
    logging.info(f"following: {user}")

class Listener(StreamListener):
    # A mastodon status has appeared.
    def on_update(self, status):
        logging.debug(status)

        user = status['account']['username']
        if user not in watch_list.get():
            return

        payload = {
            'username': user,
            'message': status['content'],
            'url': status['url'],
        }
        logging.debug(payload)
        # An exception here would end the stream, so log it and carry on
        try:
            # Send the mastodon post to RabbitMQ to be picked up and posted to Discord
            publisher.publish(payload)
        except Exception as e:
            logging.error(f"Could not publish to rabbitmq: {e}")

# The streaming connection gets closed by the server every few minutes, so reconnect when it does
while True:
    try:
        m.stream_public(Listener(), local=True)
    except MastodonNetworkError as e:
        logging.warning(f"Stream closed, reconnecting: {e}")
    except Exception:
        logging.exception("Stream failed, reconnecting")
    time.sleep(2)
