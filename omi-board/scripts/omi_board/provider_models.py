"""The model names an account's provider offers, read from its list endpoint. Names only: the caller saves the
ones the user keeps (`squad_config.set_models`).

`fetch` waits on the network: call it outside any transaction. Its errors name the HTTP status or the network
reason, never a header, so the secret cannot leak through them.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import squad_config
from .shared.domain.errors import BoardError

ANTHROPIC_BASE = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"
OAUTH_BETA = "oauth-2025-04-20"
TIMEOUT = 15
MAX_PAGES = 10
# urllib's default agent ("Python-urllib/3.x") is refused by Cloudflare-fronted gateways (error 1010).
USER_AGENT = "omi-board/" + json.loads(
    (Path(__file__).resolve().parents[2] / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def _fail(reason) -> BoardError:
    return BoardError(f"could not fetch models: {reason}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A 3xx is an error, never followed: urllib would re-send the secret's header to wherever it points."""
    def redirect_request(self, *args, **kwargs):
        return None


def _open(request, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)


def _get(url: str, headers: dict, opener) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **headers})
    try:
        with opener(request, timeout=TIMEOUT) as response:
            if response.status != 200:
                raise _fail(response.status)
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        exc.close()
        raise _fail(exc.code) from None
    except urllib.error.URLError as exc:
        raise _fail(exc.reason if isinstance(exc.reason, str) else type(exc.reason).__name__) from None
    except ValueError:   # bad JSON or bad UTF-8
        raise _fail("bad JSON") from None
    except OSError as exc:   # timeout, reset connection
        raise _fail(type(exc).__name__) from None
    if not isinstance(data, dict):
        raise _fail("unexpected answer")
    return data


def _names(data: dict, field: str, key: str) -> list[str]:
    entries = data.get(field)
    if not isinstance(entries, list):
        raise _fail("unexpected answer")
    return [e[key] for e in entries if isinstance(e, dict) and isinstance(e.get(key), str) and e[key]]


def _anthropic(base: str, headers: dict, opener) -> list[str]:
    """GET {base}/v1/models, following has_more with ?after_id=<last_id> up to MAX_PAGES pages."""
    url, names = f"{base}/v1/models", []
    page_url = url
    for _ in range(MAX_PAGES):
        data = _get(page_url, {**headers, "anthropic-version": ANTHROPIC_VERSION}, opener)
        page = _names(data, "data", "id")
        names += page
        last = data.get("last_id") if isinstance(data.get("last_id"), str) else (page[-1] if page else None)
        if data.get("has_more") is not True or not last:
            break
        page_url = f"{url}?after_id={urllib.parse.quote(last, safe='')}"
    return names


def fetch(account: dict, secret: str, opener=None) -> list[str]:
    """Sorted, unique model names of `account` (kind, protocol, auth_header, base_url) using `secret`.
    `opener` defaults to `_open` (urllib, redirects refused), looked up per call so tests can patch it."""
    opener = opener or _open
    base = (account.get("base_url") or "").rstrip("/")
    protocol = account.get("protocol")
    if base and urllib.parse.urlsplit(base).scheme not in ("http", "https"):
        raise BoardError(f"base_url '{base}' must start with http:// or https://")
    if account.get("kind") == "subscription":
        names = _anthropic(ANTHROPIC_BASE, {"Authorization": f"Bearer {secret}", "anthropic-beta": OAUTH_BETA},
                           opener)
    elif protocol == "anthropic-messages":
        header = ({"x-api-key": secret} if account.get("auth_header") == "x-api-key"
                  else {"Authorization": f"Bearer {secret}"})
        names = _anthropic(base or ANTHROPIC_BASE, header, opener)
    elif protocol in ("openai-chat", "openai-responses", "google"):
        if not base:
            raise BoardError(f"a {protocol} account needs a base_url to fetch models")
        if protocol == "google":
            names = [n.removeprefix("models/")
                     for n in _names(_get(f"{base}/models", {"x-goog-api-key": secret}, opener), "models", "name")]
        else:
            names = _names(_get(f"{base}/models", {"Authorization": f"Bearer {secret}"}, opener), "data", "id")
    else:
        raise BoardError(f"cannot fetch models for protocol '{protocol}'")
    return sorted(set(n for n in names if n))


def for_account(conn, name: str) -> list[str]:
    """`fetch` for the stored account `name`. `conn` must not be in a transaction: the fetch waits on the network."""
    account = squad_config._account_dict(conn, squad_config._account(conn, name))
    return fetch(account, squad_config.secret_of(conn, name))
