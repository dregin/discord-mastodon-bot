"""Settings and names shared by the services. Everything can be overridden with an environment variable."""
import logging
import os
from typing import Any, NamedTuple

# mongo
MONGO_URI = os.environ.get('MONGO_URI', 'mongodb://mongo:27017/')
MONGO_DB = os.environ.get('MONGO_DB', 'mastocord')
MONGO_USERS_COLLECTION = os.environ.get('MONGO_USERS_COLLECTION', 'watched_users')
MONGO_REPORTS_COLLECTION = os.environ.get('MONGO_REPORTS_COLLECTION', 'reports')
MONGO_STATE_COLLECTION = os.environ.get('MONGO_STATE_COLLECTION', 'state')

# rabbitmq. Special characters in the user or password must be URL encoded.
RABBITMQ_URL = os.environ.get('RABBITMQ_URL', 'amqp://guest:guest@rabbit/%2f')
SNOOPER_QUEUE = 'masto_posts_to_snoop'
# Services that can't talk to discord themselves put their alerts here, for the snooper bot to post
ALERT_QUEUE = 'bot_alerts'


def env_value(name, default):
    """An environment variable, or the default if unset or empty. Docker compose passes unset ones as empty."""
    return os.environ.get(name) or default


def setup_logging():
    logging.basicConfig(level=os.environ.get('LOG_LEVEL', 'INFO').upper())


class Collections(NamedTuple):
    users: Any  # watched mastodon users
    reports: Any  # the reports being tracked
    state: Any  # small bits of bookkeeping, like when the daily summary was last posted


def open_collections():
    """Return the collections, making sure they have the indexes they rely on."""
    # Imported here so a service that doesn't use mongo doesn't need pymongo
    from pymongo import MongoClient

    db = MongoClient(MONGO_URI)[MONGO_DB]
    collections = Collections(db[MONGO_USERS_COLLECTION], db[MONGO_REPORTS_COLLECTION], db[MONGO_STATE_COLLECTION])
    collections.users.create_index('username', unique=True)
    collections.reports.create_index('report_id', unique=True)
    return collections
