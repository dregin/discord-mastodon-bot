"""Questions to ask the mastodon instance that need no login."""
import json
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def lookup_local_account(base_url, name, timeout=10, opener=urlopen):
    """Return the username of a local account as the instance spells it, or None if there is no such account.

    Raises if the instance can't be asked. Remote accounts (name@other.domain) give None, because the
    snooper only sees the instance's own local timeline.
    """
    name = name.strip().lstrip('@')
    if not name or '@' in name or '/' in name:
        return None
    url = f"{base_url.rstrip('/')}/api/v1/accounts/lookup?{urlencode({'acct': name})}"
    request = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'discord-mastodon-bot'})
    try:
        with opener(request, timeout=timeout) as response:
            account = json.load(response)
    except HTTPError as e:
        if e.code == 404:
            return None
        raise
    # A local account's acct is just its username
    return account['username'] if '@' not in account.get('acct', '') else None
