"""Quota sources: where an account's quota is read from (pure data; the reader of each id is in
quota.adapters.readers.SOURCES, whose keys a test pins to these). Nothing here imports quota (OMI-385)."""
from .errors import BoardError

# In display order. `default_url` may hold `{base_url}`; None: the source reads a fixed URL (no quota_url).
QUOTA_SOURCES: dict[str, dict] = {
    "claude-subscription": {"label": "Claude Pro / Max usage", "shape": "windows", "kind": "subscription",
                            "read_cost": "~8 input tokens per read", "suggest_hosts": (), "default_url": None},
    "revid-account": {"label": "revid account balance", "shape": "balance", "kind": "api", "read_cost": "free",
                      "suggest_hosts": ("revidapi.com",), "default_url": "{base_url}/account"},
    # shortcut: the web page's own API, not documented; on a shape change the read fails into last_error
    "huyide-key-usage": {"label": "HuyIDE key usage", "shape": "balance", "kind": "api", "read_cost": "free",
                         "suggest_hosts": ("gateway.huyide.pro",), "default_url": "https://www.huyide.pro/api/key-usage"},
    "opencode-go": {"label": "OpenCode Go usage", "shape": "windows", "kind": "api", "read_cost": "free",
                    "suggest_hosts": ("opencode.ai",), "default_url": "https://opencode.ai/inference/go/v1/usage"},
}


def source_info(source_id: str) -> dict:
    info = QUOTA_SOURCES.get(source_id)
    if info is None:
        raise BoardError(f"unknown quota source '{source_id}': use {', '.join(QUOTA_SOURCES)}")
    return info


def read_url(source_id: str, base_url: str | None, quota_url: str | None) -> str | None:
    """The URL a read sends to: the account's `quota_url`, else the source's default with `{base_url}` filled."""
    if quota_url:
        return quota_url
    default = QUOTA_SOURCES.get(source_id, {}).get("default_url")
    if default is None:
        return None
    return default.replace("{base_url}", (base_url or "").rstrip("/"))


def _host(url: str | None) -> str | None:
    """The lowercase host of an absolute URL (no userinfo, no port), else None; pure, as the domain does no I/O."""
    scheme, sep, rest = (url or "").strip().partition("://")
    if not sep or not scheme.isalpha():
        return None
    host = rest.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].rpartition("@")[2].partition(":")[0]
    return host.lower() or None


def suggest_source(base_url: str | None) -> str | None:
    """The first source id whose `suggest_hosts` holds the base URL's host, else None (twin of the web's suggestSource)."""
    host = _host(base_url)
    return next((i for i, info in QUOTA_SOURCES.items() if host and host in info["suggest_hosts"]), None)
