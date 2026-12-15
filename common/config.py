"""Settings and names shared by the services. Everything can be overridden with an environment variable."""
import logging
import os

# mongo. The database and collection names match what is already stored, so don't change the defaults.
MONGO_URI = os.environ.get('MONGO_URI', 'mongodb://mongo:27017/')
MONGO_DB = os.environ.get('MONGO_DB', 'config')
MONGO_COLLECTION = os.environ.get('MONGO_COLLECTION', 'transactions')

# Documents in the collection are told apart by their 'purpose' field
PURPOSE_USER_TRACKING = 'user_tracking'

# rabbitmq. Special characters in the user or password must be URL encoded.
RABBITMQ_URL = os.environ.get('RABBITMQ_URL', 'amqp://guest:guest@rabbit/%2f')
SNOOPER_QUEUE = 'masto_posts_to_snoop'


def setup_logging():
    logging.basicConfig(level=os.environ.get('LOG_LEVEL', 'INFO').upper())


def mongo_collection():
    # Imported here so a service that doesn't use mongo doesn't need pymongo
    from pymongo import MongoClient
    return MongoClient(MONGO_URI)[MONGO_DB][MONGO_COLLECTION]
