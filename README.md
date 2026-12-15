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
Forwards posts from watched Mastodon users to a Discord channel. Manage the list in Discord with
`!snooper add <user>`, `!snooper remove <user>` and `!snooper list`.

# Configuration
Rename `.env.SAMPLE` to `.env` and update the variables with your own.

# Deployment
`docker-compose up -d`

# Tests
The report tracker's pure logic lives in `report_tracker/logic.py`:

```
cd report_tracker && python -m unittest
```
