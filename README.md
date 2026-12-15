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

# Data
MongoDB database `config` holds the `watched_users` and `reports` collections.

# Backups
The data is in the `config` database. That name is reserved by MongoDB, so `mongodump` leaves the database out
unless you name it. Back up and check with:

```
docker compose exec -T mongo mongodump --db config --archive --gzip > mongo-config.archive.gz
docker compose exec -T mongo mongorestore --nsInclude 'config.*' --nsExclude 'config.system.*' --archive --gzip < mongo-config.archive.gz
```

(The second command restores over the live data, so use `--nsFrom` and `--nsTo` to restore into a scratch database to check a backup.)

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
