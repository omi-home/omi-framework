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
                    "suggest_hosts": ("opencode.ai/inference/go",),
                    "default_url": "https://opencode.ai/inference/go/v1/usage"},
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


def _host_path(url: str | None) -> tuple[str | None, str]:
    """The lowercase host (no userinfo, no port) and the path (no leading slash, no query) of an absolute URL, else
    (None, ""); pure, as the domain does no I/O."""
    scheme, sep, rest = (url or "").strip().partition("://")
    if not sep or not scheme.isalpha():
        return None, ""
    netloc, _, path = rest.split("?", 1)[0].split("#", 1)[0].partition("/")
    return netloc.rpartition("@")[2].partition(":")[0].lower() or None, path


def _fits(entry: str, host: str, path: str) -> bool:
    """A `suggest_hosts` entry is a host, or a host and a path the URL's path must be or lie below (whole parts)."""
    entry_host, _, entry_path = entry.partition("/")
    return host == entry_host and (not entry_path or f"{path}/".startswith(f"{entry_path}/"))


def suggest_source(base_url: str | None) -> str | None:
    """The first source id with a `suggest_hosts` entry (a host, or a host and a path) that the base URL fits, else
    None (twin of the web's suggestSource)."""
    host, path = _host_path(base_url)
    return next((i for i, info in QUOTA_SOURCES.items()
                 if host and any(_fits(entry, host, path) for entry in info["suggest_hosts"])), None)
