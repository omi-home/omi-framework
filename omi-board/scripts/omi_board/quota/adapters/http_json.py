"""What the API quota readers share: one HTTP JSON read that fails only as a BoardError, and a safe number."""
import json
import math

from ...shared.domain.errors import BoardError


def number(value):
    """The value when it is a finite int/float (not a bool) that SQLite can store (an int within 64 bits), else None."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        finite = math.isfinite(value)
    except OverflowError:   # an int too large for a float
        return None
    if not finite or (isinstance(value, int) and not -2**63 <= value <= 2**63 - 1):
        return None
    return value


def fetch_json(opener, request, tag: str, timeout: int = 15):
    """The JSON body of `request`, opened with `opener` (default urllib.request.urlopen). `tag` starts every error."""
    import urllib.error
    import urllib.request
    try:
        with (opener or urllib.request.urlopen)(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        with exc:
            raise BoardError(f"{tag}: HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise BoardError(f"{tag}: request failed ({type(exc.reason).__name__})") from None
    except ValueError:
        raise BoardError(f"{tag}: answer is not JSON") from None
    except OSError as exc:
        raise BoardError(f"{tag}: request failed ({type(exc).__name__})") from None
