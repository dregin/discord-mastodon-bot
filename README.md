# Introduction

A Discord bot for Mastodon instance moderators. It has three features, and tells you when it is in trouble.

## Report tracker
Watches the Mastodon admin reports API and posts each new report to a Discord channel:

```
🔴 **Open**
Report #1254 (spam) received from *dregotest* against *conor*.
Reported account: remote (mastodon.social), account 1 day old, 7 posts, 0 followers, suspended. No earlier reports against this account.
Reporter: local, account 3 years 9 months old, 30 posts, 95 followers. 2 earlier reports from this reporter (0 open, 2 resolved).
Comment: Test report
Link: https://mastodon.ie/admin/reports/1254
```

- The first line is kept up to date as the report is assigned or resolved, and each change (assignment, resolution,
  category or rule changes, notes) is posted in a thread on the message.
- The two lines of context come from what Mastodon already returns with the report, plus a count of earlier
  reports. Email and IP addresses are deliberately left out.
- **Reminders.** A report that has had nobody assigned for 12 hours is mentioned in the channel, pinging the
  `moderator` role, and again every 24 hours. Only between 9:00 and 21:00 Irish time. The role has to be
  mentionable (a Discord role setting), or the bot needs the "Mention Everyone" permission, or the ping won't notify
  anyone.
- **Morning summary.** At 9:00 a list of what is still open, if anything is.

All of that can be changed, see the settings at the bottom of `.env.SAMPLE`.

## Snooper
Forwards public posts from watched local Mastodon users to a Discord channel. Anyone can run
`!snooper list`. Server administrators and the `admin` and `moderator` roles (change them with
`SNOOPER_MANAGER_ROLES`) can run `!snooper add <user>` and `!snooper remove <user>`.
`add` checks the account exists on the instance and uses the name as the instance spells it.

## Domain blocks
Moderators and admins (the same people who can manage the snooper) can manage the instance's domain block list from Discord:

- `!domain example.com` shows what Mastodon has on the domain: whether it is blocked, how, when and why.
- `!domain block example.com` blocks it with severity `suspend`. Add `silence` or `noop` to choose another, for
  example `!domain block example.com silence`. A domain that is already blocked is left alone.
- `!domain unblock example.com` takes it off the list.

Blocking a domain also covers its subdomains, and the bot refuses to block the instance's own domain. Each block records
who made it from Discord in the private comment, and is written to the bot's log. Suspending is hard to undo: removing the
block doesn't bring back what it deleted.

This needs its own token, `MASTODON_DOMAIN_TOKEN`, with the scopes `admin:read:domain_blocks` and
`admin:write:domain_blocks`. Without it the commands say they aren't set up. Add `admin:read:accounts` to also see how
many accounts the instance knows from a domain.

## Alerts
The bots say so in Discord when they are in trouble, in the moderation channel unless `DISCORD_ALERT_CHANNEL_NAME` says
otherwise. One message when something goes down, and one when it is back:

- the report tracker can't fetch reports from Mastodon, or can't post to Discord
- the snooper can't read the Mastodon timeline, can't reach its queue, or is far behind
- a bot keeps restarting (4 starts within 15 minutes)

"Down" means 6 failures in a row, about a minute. The Mastodon reader has no Discord connection of its own, so it
leaves its alerts in a queue for the snooper bot to post.

# How it fits together
- `bot` is the Discord bot. One process and one Discord connection run the report tracker, the snooper and the
  domain commands, each in its own module under `bot/`, with `core.py` holding what they share. The report tracker
  and the domain commands use separate Mastodon tokens, so a token only has the permissions its job needs.
- `mastodon` reads the instance's public timeline and queues the posts of watched users for the bot. It has no
  Discord connection, so it leaves its alerts in a queue for the bot to post.
- `mongo` holds the watch list, the reports being tracked and a little state. `rabbit` carries the queues.

# Configuration
Rename `.env.SAMPLE` to `.env` and update the variables with your own.

# Deployment
`docker-compose up -d`

# Development
To try a change without touching the real channels, make a `.env.dev` from `.env.dev.SAMPLE` and use `./dev.sh`
in place of `docker compose`:

```
./dev.sh up -d --build
./dev.sh logs -f bot
./dev.sh down
```

The dev stack has its own containers, database (`data/mongo-dev`) and queue, and posts everything to `#bot-test`.
It answers to `?` rather than `!` (`?snooper`, `?domain`), so it doesn't answer the same commands as the real bot when they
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
The `bot` and `mastodon` services list their direct dependencies in `requirements.in`. `requirements.txt` is generated from it with
every package, direct or not, pinned to an exact version and hash, and the images install it with
`--require-hashes`. To change a dependency, edit the `.in` file and run `./update_deps.sh` (add `--upgrade`
to move everything to the newest versions), then commit the result. The base images are pinned by digest
in the Dockerfiles and `docker-compose.yml`, so updating one is a deliberate edit.

# Tests
No dependencies needed: `./run_tests.sh`
