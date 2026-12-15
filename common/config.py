"""Settings and names shared by the services. Everything can be overridden with an environment variable."""
import logging
import os

# mongo
MONGO_URI = os.environ.get('MONGO_URI', 'mongodb://mongo:27017/')
MONGO_DB = os.environ.get('MONGO_DB', 'config')
MONGO_USERS_COLLECTION = os.environ.get('MONGO_USERS_COLLECTION', 'watched_users')
MONGO_REPORTS_COLLECTION = os.environ.get('MONGO_REPORTS_COLLECTION', 'reports')
# Both used to live in this one collection. It is left as it is after the data is copied out, as a backup.
MONGO_LEGACY_COLLECTION = os.environ.get('MONGO_LEGACY_COLLECTION', 'transactions')

# rabbitmq. Special characters in the user or password must be URL encoded.
RABBITMQ_URL = os.environ.get('RABBITMQ_URL', 'amqp://guest:guest@rabbit/%2f')
SNOOPER_QUEUE = 'masto_posts_to_snoop'


def setup_logging():
    logging.basicConfig(level=os.environ.get('LOG_LEVEL', 'INFO').upper())


def open_collections():
    """Return (watched users, reports), first copying data out of the old shared collection if that hasn't been done."""
    # Imported here so a service that doesn't use mongo doesn't need pymongo
    from pymongo import MongoClient
    from common.migrate import migrate_legacy_collection

    db = MongoClient(MONGO_URI)[MONGO_DB]
    users = db[MONGO_USERS_COLLECTION]
    reports = db[MONGO_REPORTS_COLLECTION]
    users.create_index('username', unique=True)
    reports.create_index('report_id', unique=True)
    migrate_legacy_collection(db[MONGO_LEGACY_COLLECTION], users, reports, db['migrations'])
    return users, reports
