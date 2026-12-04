"""Credential loading for local Python and Google Colab runtimes."""

from __future__ import annotations

import os
from collections.abc import Callable


def _colab_secret(name: str) -> str | None:
    try:
        from google.colab import userdata  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        value = userdata.get(name)
    except Exception:
        return None
    return value if isinstance(value, str) and value else None


def load_secret(name: str, environ: dict[str, str] | None = None,
                secret_getter: Callable[[str], str | None] | None = None) -> str:
    """Load one credential from the process environment or Colab Secrets."""
    env = os.environ if environ is None else environ
    get_secret = _colab_secret if secret_getter is None else secret_getter
    value = env.get(name) or get_secret(name)
    if not value:
        raise RuntimeError(f"Missing required configuration: {name}")
    return value


def load_supabase_credentials(
    environ: dict[str, str] | None = None,
    secret_getter: Callable[[str], str | None] | None = None,
) -> tuple[str, str]:
    """Read URL/key from environment first, then Colab Secrets; never print them."""
    env = os.environ if environ is None else environ
    get_secret = _colab_secret if secret_getter is None else secret_getter
    url = env.get("SUPABASE_URL") or get_secret("SUPABASE_URL")
    key = env.get("SUPABASE_KEY") or get_secret("SUPABASE_KEY")
    missing = [name for name, value in (("SUPABASE_URL", url), ("SUPABASE_KEY", key)) if not value]
    if missing:
        raise RuntimeError("Missing required configuration: " + ", ".join(missing))
    assert url is not None and key is not None
    return url, key


def create_supabase_client():
    """Create a non-persistent Supabase client from trusted runtime secrets."""
    from supabase import create_client
    from supabase.lib.client_options import ClientOptions

    url, key = load_supabase_credentials()
    return create_client(
        url,
        key,
        options=ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            postgrest_client_timeout=15,
            schema="public",
        ),
    )
