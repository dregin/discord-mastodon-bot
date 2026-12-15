import json
import logging
import os
import time

from mastodon import Mastodon, MastodonNetworkError, StreamListener

from common.config import PURPOSE_USER_TRACKING, SNOOPER_QUEUE, mongo_collection, setup_logging
from common.rabbit import RabbitQueue

# Load the ENV vars from .env
mastodon_base_url = os.environ['MASTODON_BASE_URL'] # https://mastodon.ie
mastodon_access_token = os.environ['MASTODON_ACCESS_TOKEN']
setup_logging()

# How long the list of watched users is reused before asking mongo again
WATCH_LIST_TTL = 10

m = Mastodon(access_token = mastodon_access_token, api_base_url = mastodon_base_url)

mongo_trans = mongo_collection()

def load_tracked_users():
    return {user['username'] for user in mongo_trans.find({'purpose': PURPOSE_USER_TRACKING})}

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

watch_list = WatchList(WATCH_LIST_TTL)
publisher = RabbitQueue(SNOOPER_QUEUE)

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
            publisher.publish(json.dumps(payload))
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
