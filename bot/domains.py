"""Parsing and wording for the !domain commands. Nothing here talks to Mastodon or Discord, so it is easy to test."""
import logging
import re

SEVERITIES = ('silence', 'suspend', 'noop')
DEFAULT_SEVERITY = 'suspend'

# What each severity does, in words a moderator can check before running the command
SEVERITY_MEANING = {
    'silence': "hidden from public timelines and search, follows still work",
    'suspend': "no federation, its accounts' data is removed",
    'noop': "recorded but nothing is restricted",
}

_LABEL = re.compile(r'^[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?$')


def normalize_domain(text):
    """The domain as Mastodon stores it (lower case, punycode), or None if this isn't a plain domain name.
    Addresses, URLs, wildcards and anything with spaces are refused rather than guessed at."""
    domain = (text or '').strip().lower().rstrip('.')
    if not domain or len(domain) > 253:
        return None
    try:
        domain = domain.encode('idna').decode('ascii')
    except UnicodeError:
        return None
    labels = domain.split('.')
    if len(labels) < 2 or not all(_LABEL.match(label) for label in labels):
        return None
    if labels[-1].isdigit():  # an IP address, not a name
        return None
    return domain


def covers_own_instance(domain, own_host):
    """Whether blocking this domain would block the instance itself, which includes any parent of its address."""
    own_host = (own_host or '').lower()
    return own_host == domain or own_host.endswith('.' + domain)


def find_block(blocks, domain):
    """The existing block for exactly this domain, or None."""
    return next((block for block in blocks if block['domain'].lower() == domain), None)


def _date(value):
    return value.strftime('%Y-%m-%d') if hasattr(value, 'strftime') else str(value or 'unknown')


def describe_block(block):
    parts = [f"{block['severity']} ({SEVERITY_MEANING.get(block['severity'], 'unknown severity')})"]
    if block.get('reject_media'):
        parts.append("media rejected")
    if block.get('reject_reports'):
        parts.append("reports rejected")
    if block.get('obfuscate'):
        parts.append("name obfuscated")
    return ', '.join(parts)


def format_info(domain, block, accounts=None):
    """What Mastodon knows about a domain. `accounts` is how many of its accounts the instance has seen, as text,
    if known."""
    lines = [f"**{domain}**"]
    if block:
        lines.append(f"Blocked: {describe_block(block)}. Since {_date(block.get('created_at'))}.")
        if block.get('private_comment'):
            lines.append(f"Moderator comment: {block['private_comment']}")
        if block.get('public_comment'):
            lines.append(f"Public reason: {block['public_comment']}")
    else:
        lines.append("Not blocked. (Blocks on a parent domain also cover its subdomains.)")
    if accounts is not None:
        lines.append(f"Known accounts from this domain: {accounts}")
    return '\n'.join(lines)


# ---- The calls to Mastodon. `m` is a Mastodon.py client, passed in so these can be tested with a stand-in.

MAX_PAGES = 30  # Mastodon sends about 100 at a time, so this is plenty and stops a runaway loop


def fetch_all(fetch_page, max_pages=MAX_PAGES):
    """Every item from a Mastodon list that comes in pages, newest first, and whether it got to the end.
    Mastodon.py's own fetch_remaining fails on some of these lists, so this asks for each page with max_id."""
    items, seen, max_id = [], set(), None
    for _ in range(max_pages):
        page = list(fetch_page(max_id) or [])
        new = [item for item in page if item['id'] not in seen]
        if not new:
            return items, True
        items.extend(new)
        seen.update(item['id'] for item in new)
        max_id = page[-1]['id']
    return items, False


def all_domain_blocks(m):
    blocks, complete = fetch_all(lambda max_id: m.admin_domain_blocks(limit=200, max_id=max_id))
    if not complete:
        raise RuntimeError("The block list is too long to read in full")  # better than saying a block doesn't exist
    return blocks


def count_domain_accounts(m, domain):
    """How many remote accounts from this domain the instance knows, as text, or None. It needs a scope the token
    may lack."""
    try:
        accounts, complete = fetch_all(lambda max_id: m.admin_accounts_v2(origin='remote', by_domain=domain,
                                                                           limit=200, max_id=max_id))
    except Exception as e:
        logging.info(f"Could not count accounts from {domain}: {e}")
        return None
    return f"{len(accounts):,}" if complete else f"{len(accounts):,} or more"


def domain_info(m, domain):
    return format_info(domain, find_block(all_domain_blocks(m), domain), count_domain_accounts(m, domain))


def block_domain(m, domain, severity, moderator):
    existing = find_block(all_domain_blocks(m), domain)
    if existing:
        return f"{domain} is already blocked: {describe_block(existing)}. Use `unblock` first to change it."
    m.admin_create_domain_block(domain, severity=severity, private_comment=f"Blocked from Discord by {moderator}")
    return f"Blocked {domain}: {severity} ({SEVERITY_MEANING[severity]})."


def unblock_domain(m, domain):
    existing = find_block(all_domain_blocks(m), domain)
    if existing is None:
        return f"{domain} is not on the block list."
    m.admin_delete_domain_block(existing['id'])
    return f"Removed {domain} from the block list. It was: {describe_block(existing)}."
