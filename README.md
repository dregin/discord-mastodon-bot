# Introduction

A Discord bot for Mastodon instance moderators. It has two features.

## Report tracker
Watches the Mastodon admin reports API and posts each new report to a Discord channel:

```
🔴 **Open**
Report #1254 (spam) received from *dregotest* against *conor*.
Comment: Test report
Link: https://mastodon.ie/admin/reports/1254
```

The first line is kept up to date as the report is assigned or resolved, and each change
(assignment, resolution, category or rule changes, notes) is posted in a thread on the message.

## Snooper
Forwards public posts from watched local Mastodon users to a Discord channel. Anyone can run
`!snooper list`. Server administrators and the `admin` and `moderator` roles (change them with
`SNOOPER_MANAGER_ROLES`) can run `!snooper add <user>` and `!snooper remove <user>`.
`add` checks the account exists on the instance and uses the name as the instance spells it.

# Configuration
Rename `.env.SAMPLE` to `.env` and update the variables with your own.

# Deployment
`docker-compose up -d`

# Development
To try a change without touching the real channels, make a `.env.dev` from `.env.dev.SAMPLE` and use `./dev.sh`
in place of `docker compose`:

```
./dev.sh up -d --build
./dev.sh logs -f report_tracker
./dev.sh down
```

The dev stack has its own containers, database (`data/mongo-dev`) and queue, and posts everything to `#bot-test`.
It answers to `?snooper` rather than `!snooper`, so it doesn't answer the same commands as the real bot when they
share a Discord token.

# Data
MongoDB database `mastocord` holds the `watched_users` and `reports` collections.

# Backups
```
docker compose exec -T mongo mongodump --db mastocord --archive --gzip > mastocord.archive.gz
```

To check a backup, restore it into a scratch database instead of over the live one, compare, and drop the scratch database:

```
docker compose exec -T mongo mongorestore --nsFrom 'mastocord.$collection$' --nsTo 'scratch.$collection$' --archive --gzip < mastocord.archive.gz
```

# Health
Each container touches a file while it is working, and Docker's health check fails if it goes quiet for two
minutes. See `docker compose ps`.

# Dependencies
Each service lists its direct dependencies in `requirements.in`. `requirements.txt` is generated from it with
every package, direct or not, pinned to an exact version and hash, and the images install it with
`--require-hashes`. To change a dependency, edit the `.in` file and run `./update_deps.sh` (add `--upgrade`
to move everything to the newest versions), then commit the result. The base images are pinned by digest
in the Dockerfiles and `docker-compose.yml`, so updating one is a deliberate edit.

# Tests
No dependencies needed: `./run_tests.sh`
