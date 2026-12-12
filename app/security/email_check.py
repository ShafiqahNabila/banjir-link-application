"""Checks to stop fake and throwaway emails at sign-up."""
import logging
import re
from functools import lru_cache
from pathlib import Path

import dns.exception
import dns.resolver

from app import config

logger = logging.getLogger(__name__)

# Simple, strict pattern: something@domain.tld
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}$")


@lru_cache
def _disposable_domains() -> frozenset:
    path = Path(__file__).with_name("disposable_domains.txt")
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.strip().lower() for line in lines if line.strip() and not line.startswith("#")
    )


def _domain_has_mail_server(domain: str) -> bool:
    """True if the domain can receive email (has MX records)."""
    try:
        dns.resolver.resolve(domain, "MX", lifetime=3)
        return True
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return False
    except dns.exception.Timeout:
        # DNS is slow: let it through rather than block a real user.
        # Supabase's verification email is the final check anyway.
        logger.warning("MX lookup timed out for %s", domain)
        return True


def check_email(email: str) -> str | None:
    """Return an error message if the email is not acceptable, otherwise None."""
    email = (email or "").strip()
    if len(email) > 254 or not EMAIL_PATTERN.match(email):
        return "Please enter a valid email address."

    domain = email.rsplit("@", 1)[1].lower()
    if ".." in domain or domain.startswith((".", "-")):
        return "Please enter a valid email address."

    if domain in _disposable_domains():
        return "Temporary email addresses are not allowed. Please use your real email."

    if config.CHECK_EMAIL_MX and not _domain_has_mail_server(domain):
        return "This email domain cannot receive emails. Please check for typos."

    return None
