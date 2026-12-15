#!/bin/sh
# Runs every test. Needs only python, no installed dependencies.
set -e
cd "$(dirname "$0")"
python3 -m unittest discover -s tests -t .
(cd report_tracker && python3 -m unittest discover)
(cd mastodon && python3 -m unittest discover)
(cd discord && python3 -m unittest discover)
