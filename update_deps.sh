#!/bin/sh
# Re-resolve and re-hash the dependencies of every service into its requirements.txt, from its requirements.in.
# Run it after editing a requirements.in, and commit the result. Add --upgrade to move to newer versions.
set -e
cd "$(dirname "$0")"
docker run --rm -v "$PWD":/src -w /src python:3.14.9-alpine3.24@sha256:dbeb11d16bb95c3a7e3c25c842cb9f20cbc8c18f8be0461a4a0dcc861ad386a0 sh -c '
  pip install -q --no-cache-dir pip-tools==7.7.0 2>&1 | grep -iv "notice\|warning" || true
  for service in discord mastodon report_tracker; do
    pip-compile --quiet --generate-hashes --strip-extras "$@" $service/requirements.in --output-file $service/requirements.txt
  done
' sh "$@"
