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

rmq_url = 'amqp://guest:guest@rabbit/%2f'
rmq_params = pika.URLParameters(rmq_url)
rmq_params.socket_timeout = 5

m = Mastodon(access_token = mastodon_access_token, api_base_url = mastodon_base_url)

mongo_uri = 'mongodb://mongo:27017/'
mongo_client = MongoClient(mongo_uri)
mongo_db = mongo_client.config
mongo_trans = mongo_db.transactions

# Log the mastodon users we're tracking
try:
    for user in mongo_trans.find({'purpose': 'user_tracking'}):
        logging.info(f"following: {user}")
except Exception as e:
    logging.error(e)

class Listener(StreamListener):
    # A mastodon status has appeared.
    def on_update(self, status):
        logging.debug(status)

        # Get a list of the mastodon users we're tracking
        try:
            tracked_masto_users = mongo_trans.find({'purpose': 'user_tracking'})
            tracked_masto_users = [user['username'] for user in tracked_masto_users]
            logging.debug(tracked_masto_users)
        except Exception as e:
            logging.error(e)

        user = status['account']['username']

        if user not in tracked_masto_users:
            return

        payload = {}
        payload['username'] = status['account']['username']
        payload['message'] = status['content']
        payload['url'] = status['url']
        logging.debug(payload)
        # An exception here would end the stream, so log it and carry on
        try:
            # Send the mastodon post to RabbitMQ to be picked up and posted to Discord
            connection = pika.BlockingConnection(rmq_params)
            try:
                channel = connection.channel()
                channel.queue_declare(queue='masto_posts_to_snoop')
                channel.basic_publish(exchange='', routing_key='masto_posts_to_snoop', body=f'{json.dumps(payload)}')
            finally:
                connection.close()
        except Exception as e:
            logging.error(e)

# The streaming connection gets closed by the server every few minutes, so reconnect when it does
while True:
    try:
        m.stream_public(Listener(), local=True)
    except MastodonNetworkError as e:
        logging.warning(f"Stream closed, reconnecting: {e}")
    except Exception:
        logging.exception("Stream failed, reconnecting")
    time.sleep(2)
