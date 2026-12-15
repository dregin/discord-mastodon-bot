#!/bin/sh
# docker compose for the dev stack: its own containers, database and queue, posting to #bot-test and using the
# ? command prefix, so it can run next to the real bot. Everything after the script name goes to docker compose:
#   ./dev.sh up -d --build      ./dev.sh logs -f report_tracker      ./dev.sh down
set -e
cd "$(dirname "$0")"
[ -f .env.dev ] || { echo "Create .env.dev first, from .env.dev.SAMPLE" >&2; exit 1; }
exec docker compose -p discord-mastodon-bot-dev --env-file .env.dev "$@"
