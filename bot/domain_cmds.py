import asyncio
import logging
import os
from urllib.parse import urlsplit

from discord.ext import commands
from mastodon import Mastodon, MastodonError

from core import bot, is_manager, mastodon_base_url
from domains import (DEFAULT_SEVERITY, SEVERITIES, block_domain, covers_own_instance, domain_info, normalize_domain,
                     unblock_domain)

# ---- Domain blocks. These use their own Mastodon token, which is the only one allowed to change blocks.

domain_token = os.environ.get('MASTODON_DOMAIN_TOKEN')
own_host = urlsplit(mastodon_base_url).hostname

def mastodon_client():
    return Mastodon(access_token=domain_token, api_base_url=mastodon_base_url, request_timeout=30)

async def run_domain_command(ctx, action, *args):
    """Runs one of the functions above in a thread, and reports what happened. Mastodon's errors are shown, since
    they say things like a missing scope or an unknown domain, and the token never appears in them."""
    if not domain_token:
        await ctx.send("Domain commands aren't set up: MASTODON_DOMAIN_TOKEN is missing.")
        return
    try:
        message = await asyncio.to_thread(lambda: action(mastodon_client(), *args))
    except MastodonError as e:
        logging.exception("Domain command failed")
        await ctx.send(f"Mastodon refused the request: {e}")
        return
    except Exception:
        logging.exception("Domain command failed")
        await ctx.send("Could not reach Mastodon, check the logs.")
        return
    await ctx.send(message)

@bot.group(invoke_without_command=True, usage="<domain>", brief="Look up, block or unblock a domain",
           help="`domain <domain>` shows what Mastodon has on a domain: whether it is blocked, how, since when and "
                "why. Use `domain block` and `domain unblock` to change the block list. "
                "Moderators and admins only.")
@commands.check(is_manager)
async def domain(ctx, name=commands.parameter(default=None, description="the domain, e.g. example.com")):
    if name is None:
        await ctx.send(f"`{ctx.prefix}domain <domain>` shows what Mastodon knows about it, "
                       f"`{ctx.prefix}domain block <domain> [{'|'.join(SEVERITIES)}]` blocks it "
                       f"({DEFAULT_SEVERITY} unless you say otherwise), "
                       f"`{ctx.prefix}domain unblock <domain>` unblocks it.")
        return
    name = normalize_domain(name)
    if name is None:
        await ctx.send("That doesn't look like a domain name, give it as `example.com`.")
        return
    await run_domain_command(ctx, domain_info, name)

@domain.command(name='block', usage="<domain> [silence|suspend|noop]", brief="Block a domain",
                help="Adds a domain to the block list, e.g. `domain block example.com`. Subdomains are covered too. "
                     "The default severity is suspend, which stops all federation and removes the domain's accounts' "
                     "data, so it can't be fully undone. silence hides its posts from public timelines and search "
                     "but leaves follows working. noop records the domain without restricting anything. A domain "
                     "that is already blocked is left alone, and the instance's own domain is refused. "
                     "Moderators and admins only.")
@commands.check(is_manager)
async def domain_block(ctx, name=commands.parameter(description="the domain to block, e.g. example.com"),
                       severity=commands.parameter(default=DEFAULT_SEVERITY,
                                                   description="silence, suspend or noop (default: suspend)")):
    domain_name = normalize_domain(name)
    if domain_name is None:
        await ctx.send("That doesn't look like a domain name, give it as `example.com`.")
        return
    severity = severity.lower()
    if severity not in SEVERITIES:
        await ctx.send(f"The severity has to be one of: {', '.join(SEVERITIES)}.")
        return
    if covers_own_instance(domain_name, own_host):
        await ctx.send(f"Not blocking {domain_name}, that would block {own_host} itself.")
        return
    logging.warning(f"{ctx.author} ({ctx.author.id}) is blocking {domain_name} ({severity})")
    await run_domain_command(ctx, block_domain, domain_name, severity, str(ctx.author))

@domain.command(name='unblock', usage="<domain>", brief="Unblock a domain",
                help="Takes a domain off the block list, e.g. `domain unblock example.com`. Anything a suspend "
                     "already removed doesn't come back. Moderators and admins only.")
@commands.check(is_manager)
async def domain_unblock(ctx, name=commands.parameter(description="the domain to unblock")):
    domain_name = normalize_domain(name)
    if domain_name is None:
        await ctx.send("That doesn't look like a domain name, give it as `example.com`.")
        return
    logging.warning(f"{ctx.author} ({ctx.author.id}) is unblocking {domain_name}")
    await run_domain_command(ctx, unblock_domain, domain_name)
