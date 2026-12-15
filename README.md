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
MongoDB database `config` holds the `watched_users` and `reports` collections. They used to share one
collection called `transactions`. On first start the services copy the data out of it, once. The old
collection is left alone as a backup and can be dropped when you no longer need it.

# Health
Each container touches a file while it is working, and Docker's health check fails if it goes quiet for two
minutes. See `docker compose ps`.

# Tests
No dependencies needed: `./run_tests.sh`
