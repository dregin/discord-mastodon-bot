"""Liveness marker for the docker health check. Each service touches a file while it is doing its work,
and the health check (python -m common.health) fails if the file hasn't been touched recently."""
import logging
import os
import sys
import time

# Each container is its own single user environment, so a fixed name in /tmp is fine
HEALTH_FILE = os.environ.get('HEALTH_FILE', '/tmp/healthy')  # noqa: S108  # nosec B108
HEALTH_MAX_AGE = int(os.environ.get('HEALTH_MAX_AGE', '120'))


def touch(path=None):
    path = path or HEALTH_FILE
    try:
        with open(path, 'a'):
            os.utime(path)
    except OSError as e:
        logging.warning(f"Could not update health file {path}: {e}")


def is_healthy(path=None, max_age=None, now=None):
    path = path or HEALTH_FILE
    max_age = HEALTH_MAX_AGE if max_age is None else max_age
    now = time.time() if now is None else now
    try:
        return now - os.path.getmtime(path) <= max_age
    except OSError:
        return False


if __name__ == '__main__':
    sys.exit(0 if is_healthy() else 1)
