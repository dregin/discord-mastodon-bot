"""Settings and names shared by the services. Everything can be overridden with an environment variable."""
import logging
import os

# mongo
MONGO_URI = os.environ.get('MONGO_URI', 'mongodb://mongo:27017/')
MONGO_DB = os.environ.get('MONGO_DB', 'mastocord')
MONGO_USERS_COLLECTION = os.environ.get('MONGO_USERS_COLLECTION', 'watched_users')
MONGO_REPORTS_COLLECTION = os.environ.get('MONGO_REPORTS_COLLECTION', 'reports')

# rabbitmq. Special characters in the user or password must be URL encoded.
RABBITMQ_URL = os.environ.get('RABBITMQ_URL', 'amqp://guest:guest@rabbit/%2f')
SNOOPER_QUEUE = 'masto_posts_to_snoop'


def setup_logging():
    logging.basicConfig(level=os.environ.get('LOG_LEVEL', 'INFO').upper())


def open_collections():
    """Return (watched users, reports), making sure they have the indexes they rely on."""
    # Imported here so a service that doesn't use mongo doesn't need pymongo
    from pymongo import MongoClient

    db = MongoClient(MONGO_URI)[MONGO_DB]
    users = db[MONGO_USERS_COLLECTION]
    reports = db[MONGO_REPORTS_COLLECTION]
    users.create_index('username', unique=True)
    reports.create_index('report_id', unique=True)
    return users, reports
