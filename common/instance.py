"""Questions to ask the mastodon instance that need no login."""
import json
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


def lookup_local_account(base_url, name, timeout=10, opener=urlopen):
    """Return the username of a local account as the instance spells it, or None if there is no such account.

    Raises if the instance can't be asked. Remote accounts (name@other.domain) give None, because the
    snooper only sees the instance's own local timeline.
    """
    if urlsplit(base_url).scheme not in ('http', 'https'):
        raise ValueError(f"MASTODON_BASE_URL must be an http or https address, not {base_url!r}")
    name = name.strip().lstrip('@')
    if not name or '@' in name or '/' in name:
        return None
    url = f"{base_url.rstrip('/')}/api/v1/accounts/lookup?{urlencode({'acct': name})}"
    # The scheme was checked above, so this can only be an http or https address
    request = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'discord-mastodon-bot'})  # noqa: S310
    try:
        with opener(request, timeout=timeout) as response:
            account = json.loads(response.read(1_000_000))
    except HTTPError as e:
        if e.code == 404:
            return None
        raise
    # A local account's acct is just its username
    return account['username'] if '@' not in account.get('acct', '') else None
