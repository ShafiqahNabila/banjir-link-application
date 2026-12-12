"""Supabase clients.

- new_auth_client(): a fresh client per request for sign-up / login, using the
  publishable key. A new one each time so one user's session can never leak
  into another user's request.
- get_admin_client(): uses the SECRET key to read/write tables. Server-side only.
"""
from functools import lru_cache

from supabase import Client, ClientOptions, create_client

from app import config


def _check_config():
    if not (config.SUPABASE_URL and config.SUPABASE_PUBLISHABLE_KEY and config.SUPABASE_SECRET_KEY):
        raise RuntimeError("Supabase settings are missing. Check your .env file.")


def new_auth_client() -> Client:
    _check_config()
    return create_client(
        config.SUPABASE_URL,
        config.SUPABASE_PUBLISHABLE_KEY,
        options=ClientOptions(persist_session=False, auto_refresh_token=False),
    )


@lru_cache
def get_admin_client() -> Client:
    _check_config()
    return create_client(
        config.SUPABASE_URL,
        config.SUPABASE_SECRET_KEY,
        options=ClientOptions(persist_session=False, auto_refresh_token=False),
    )
