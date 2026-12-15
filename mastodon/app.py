import json
import logging
import os
import time

from mastodon import Mastodon, MastodonNetworkError, StreamListener

from datetime import UTC, datetime

from common import health
from common.alerts import OutageTracker, crash_loop, format_event, record_start
from common.config import ALERT_QUEUE, SNOOPER_QUEUE, env_value, open_collections, setup_logging
from common.rabbit import RabbitQueue
from watchlist import WatchList

# Load the ENV vars from .env
mastodon_base_url = os.environ['MASTODON_BASE_URL'] # https://mastodon.ie
mastodon_access_token = os.environ['MASTODON_ACCESS_TOKEN']
setup_logging()

# How long the list of watched users is reused before asking mongo again
WATCH_LIST_TTL = 10

m = Mastodon(access_token = mastodon_access_token, api_base_url = mastodon_base_url)

collections = open_collections()
watched_users = collections.users

def load_tracked_users():
    return {user['username'] for user in watched_users.find()}

watch_list = WatchList(load_tracked_users, WATCH_LIST_TTL)
publisher = RabbitQueue(SNOOPER_QUEUE)

# This service has no Discord connection, so it leaves its alerts in a queue for the snooper bot to post
alert_queue = RabbitQueue(ALERT_QUEUE)
outages = OutageTracker(int(env_value('ALERT_AFTER_FAILURES', '6')))
STREAM_DOWN = "The snooper can't read the Mastodon timeline"

def send_alert(text):
    try:
        alert_queue.publish(json.dumps({'text': text}))
    except Exception as e:
        logging.error(f"Could not send alert, {text}: {e}")

def alert(event):
    if event:
        send_alert(format_event(event, STREAM_DOWN))

try:
    # docker restarts a crashing service without telling anyone, so count the starts and say when it keeps happening
    if crash_loop(record_start(collections.state, 'mastodon'), datetime.now(UTC)):
        send_alert("⚠️ The snooper's Mastodon reader keeps restarting (4 starts within 15 minutes). Check its logs.")
except Exception:
    logging.exception("Could not check for a restart loop")

for user in sorted(watch_list.get()):
    logging.info(f"following: {user}")

class Listener(StreamListener):
    def __init__(self):
        super().__init__()
        self.events = 0  # anything at all from the server shows the stream really connected

    def handle_heartbeat(self):
        # The server sends these regularly while the stream is open
        self.events += 1
        health.touch()

    # A mastodon status has appeared.
    def on_update(self, status):
        logging.debug(status)
        self.events += 1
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
    listener = Listener()
    error = None
    try:
        m.stream_public(listener, local=True)
    except MastodonNetworkError as e:
        error = e
        logging.warning(f"Stream closed, reconnecting: {e}")
    except Exception as e:
        error = e
        logging.exception("Stream failed, reconnecting")
    # The server ending a stream that was working is normal. One that never got going, over and over, is not.
    if listener.events:
        alert(outages.success('stream'))
    else:
        detail = f"{type(error).__name__}: {error}" if error else "the stream ended without sending anything"
        alert(outages.failure('stream', detail))
    time.sleep(2)
