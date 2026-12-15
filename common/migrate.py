"""One-off move of the watched users and reports out of the single collection they used to share."""
import logging
from datetime import datetime, timezone


MARKER_ID = 'split_legacy_collection_v1'


def classify(doc):
    """Say which new collection a document from the old one belongs in: 'user', 'report' or None."""
    if doc.get('purpose') == 'user_tracking' and doc.get('username'):
        return 'user'
    if 'report_id' in doc:
        return 'report'
    return None


def _upsert(operation, *args, **kwargs):
    # Two services starting at once can race to create the same document. The loser just retries as an update.
    from pymongo.errors import DuplicateKeyError
    try:
        operation(*args, **kwargs)
    except DuplicateKeyError:
        operation(*args, **kwargs)


def migrate_legacy_collection(legacy, users, reports, migrations):
    """Copy the documents across, once. The old collection is not changed, and it is safe to run from several services.

    A marker is stored when done, so a user who is later removed from the watch list isn't copied back on restart.
    Documents are copied oldest first, so if a report was stored twice the newer one wins.
    """
    from pymongo.errors import DuplicateKeyError
    if migrations.find_one({'_id': MARKER_ID}):
        return None
    counts = {'user': 0, 'report': 0, 'skipped': 0}
    for doc in legacy.find().sort('_id', 1):
        kind = classify(doc)
        if kind == 'user':
            _upsert(users.update_one, {'username': doc['username']}, {'$set': {'username': doc['username']}}, upsert=True)
        elif kind == 'report':
            body = {key: value for key, value in doc.items() if key != '_id'}
            _upsert(reports.replace_one, {'report_id': doc['report_id']}, body, upsert=True)
        else:
            logging.warning(f"Not copying unrecognised document {doc['_id']}")
            kind = 'skipped'
        counts[kind] += 1
    try:
        migrations.insert_one({'_id': MARKER_ID, 'at': datetime.now(timezone.utc), 'counts': counts})
    except DuplicateKeyError:
        pass
    logging.info(f"Copied {counts['user']} watched users and {counts['report']} reports "
                 f"out of the old collection ({counts['skipped']} skipped)")
    return counts
