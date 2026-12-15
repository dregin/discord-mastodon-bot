import json
import logging
import os
import time

from mastodon import Mastodon, MastodonNetworkError, StreamListener

from common import health
from common.config import SNOOPER_QUEUE, open_collections, setup_logging
from common.rabbit import RabbitQueue
from watchlist import WatchList

# Load the ENV vars from .env
mastodon_base_url = os.environ['MASTODON_BASE_URL'] # https://mastodon.ie
mastodon_access_token = os.environ['MASTODON_ACCESS_TOKEN']
setup_logging()

# How long the list of watched users is reused before asking mongo again
WATCH_LIST_TTL = 10

m = Mastodon(access_token = mastodon_access_token, api_base_url = mastodon_base_url)

watched_users, _ = open_collections()

def load_tracked_users():
    return {user['username'] for user in watched_users.find()}

watch_list = WatchList(load_tracked_users, WATCH_LIST_TTL)
publisher = RabbitQueue(SNOOPER_QUEUE)

for user in sorted(watch_list.get()):
    logging.info(f"following: {user}")

class Listener(StreamListener):
    def handle_heartbeat(self):
        # The server sends these regularly while the stream is open
        health.touch()

    # A mastodon status has appeared.
    def on_update(self, status):
        logging.debug(status)
        health.touch()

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
            publisher.publish(json.dumps(payload))
        except Exception as e:
            logging.error(f"Could not publish to rabbitmq: {e}")

# The streaming connection gets closed by the server every few minutes, so reconnect when it does
while True:
    health.touch()
    try:
        m.stream_public(Listener(), local=True)
    except MastodonNetworkError as e:
        logging.warning(f"Stream closed, reconnecting: {e}")
    except Exception:
        logging.exception("Stream failed, reconnecting")
    time.sleep(2)
