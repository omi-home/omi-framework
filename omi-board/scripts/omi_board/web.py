"""Web view of the board: static page, JSON snapshot, SSE pushes when board.db changes, and the settings write API.

Binds 127.0.0.1 only. While it runs, the `quota-poller` thread refreshes each account whose quota went stale
(quota.due), one at a time, on its own connection. GET everywhere, each request on its own read-only connection (open_readonly);
writes only under /api/settings (_ROUTES), each guarded by Host, the per-server CSRF token, Origin, a JSON
content type and a 64 KiB body cap, run in one transaction as actor `web`. Items stay read-only.
"""
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlsplit

from .accounts.use_cases import add_account as add_account_case, edit_account as edit_account_case, fetch_models, move_account as move_account_case, remove_account as remove_account_case, set_models as set_models_case
from .documents.use_cases.diff import diff as diff_doc
from .documents.use_cases.show_docs import get_doc, version_content
from .entry import wiring
from .profiles.use_cases.add_profile import add_profile as add_profile_case
from .profiles.use_cases.edit_profile import edit_profile as edit_profile_case
from .profiles.use_cases.move_profile import move_profile as move_profile_case
from .profiles.use_cases.remove_profile import remove_profile as remove_profile_case
from .quota.use_cases import due as quota_due, refresh as quota_refresh
from .settings.use_cases.set_setting import set_setting as set_setting_case
from .settings.use_cases.show import show as show_case
from .shared.adapters.sqlite.connection import open_board, open_readonly, transaction
from .shared.domain.errors import BoardError
from .shared.domain.stamps import utc_stamp
from .views.use_cases.item_detail import item_detail as item_detail_case
from .views.use_cases.snapshot import snapshot as snapshot_case

_PACKAGE = os.path.dirname(os.path.abspath(__file__)) + os.sep

WEB = (Path(__file__).resolve().parent / "web")
HOST = "127.0.0.1"
PORT_TRIES = 10
POLL_SECONDS = 0.5
PING_SECONDS = 15
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}
GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
MAX_BODY = 64 * 1024
ACTOR = "web"
POLLER_SECONDS = 60


def _is_str_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


# JSON type of every body field, checked before the use case sees it: "false" or "x" (a list of chars) never slips in.
_TYPES = {
    **dict.fromkeys(("kind", "role", "model", "effort", "level"), ("a string", lambda v: isinstance(v, str))),
    **dict.fromkeys(("protocol", "auth_header", "base_url", "secret", "account", "harness", "fast"),
                    ("a string or null", lambda v: v is None or isinstance(v, str))),
    # A "/" would make the name unreachable by the /api/settings/<entity>/<name> routes.
    "name": ("a string without '/'", lambda v: isinstance(v, str) and "/" not in v),
    "rename": ("a string without '/' or null", lambda v: v is None or (isinstance(v, str) and "/" not in v)),
    "enabled": ("true or false", lambda v: isinstance(v, bool)),
    "prices": ("an object or null", lambda v: v is None or isinstance(v, dict)),
    "add": ("a list of strings", _is_str_list),
    "remove": ("a list of strings", _is_str_list),
    "value": ("a string, whole number or true/false", lambda v: isinstance(v, (str, int))),   # bool is an int
    **dict.fromkeys(("priority", "position"),
                    ("a whole number", lambda v: isinstance(v, (str, int)) and not isinstance(v, bool))),
}


def _fields(body: dict, allowed: set, required: tuple = ()) -> dict:
    """The body's keys checked against a route's fields and _TYPES: a missing, unknown or mistyped key is a
    BoardError."""
    missing = [k for k in required if k not in body]
    if missing:
        raise BoardError(f"missing field {', '.join(missing)}")
    unknown = set(body) - allowed - set(required)
    if unknown:
        raise BoardError(f"unknown field {', '.join(sorted(unknown))}")
    for key, value in body.items():
        label, ok = _TYPES[key]
        if not ok(value):
            raise BoardError(f"field {key} must be {label}")
    return body


_ACCOUNT_ADD = {"protocol", "auth_header", "base_url", "secret", "prices"}
_ACCOUNT_EDIT = {"secret", "base_url", "protocol", "auth_header", "enabled", "prices", "rename"}
_PROFILE_EDIT = {"role", "harness", "model", "effort", "account", "rename", "level", "enabled"}


def _models(conn, body, name):
    body = _fields(body, {"add", "remove", "fast"})
    set_models_case.set_models(wiring.accounts_ports(conn), name, ACTOR, add=body.get("add") or (), remove=body.get("remove") or (),
                            fast=body.get("fast", set_models_case.KEEP))


def _refresh(conn, body, name):
    """⟳: runs outside the request transaction (see _write): quota.refresh waits on the network."""
    _fields(body, set())
    quota_refresh.refresh(wiring.quota_ports(conn), name, ACTOR, _now())


def _fetch_models(conn, body, name):
    """Runs outside the request transaction (see _write) and answers the names instead of the show: nothing is saved."""
    _fields(body, set())
    return {"models": fetch_models.for_account(wiring.accounts_ports(conn), name)}


# (method, path regex, handler(conn, body, *groups)).
_ROUTES = [
    ("PUT", r"/api/settings/setting/([^/]+)",
     lambda conn, body, key: set_setting_case(wiring.settings_ports(conn), key, _fields(body, set(), ("value",))["value"], ACTOR)),
    ("POST", r"/api/settings/account",
     lambda conn, body: add_account_case.add_account(wiring.accounts_ports(conn), actor=ACTOR, **_fields(body, _ACCOUNT_ADD, ("name", "kind")))),
    ("PUT", r"/api/settings/account/([^/]+)",
     lambda conn, body, name: edit_account_case.edit_account(wiring.accounts_ports(conn), name, ACTOR, **_fields(body, _ACCOUNT_EDIT))),
    ("DELETE", r"/api/settings/account/([^/]+)",
     lambda conn, body, name: remove_account_case.remove_account(wiring.accounts_ports(conn), name, ACTOR)),
    ("PUT", r"/api/settings/account/([^/]+)/priority",
     lambda conn, body, name: move_account_case.move_account(
         wiring.accounts_ports(conn), name, _fields(body, set(), ("priority",))["priority"], ACTOR)),
    ("PUT", r"/api/settings/account/([^/]+)/models", _models),
    ("POST", r"/api/settings/profile",
     lambda conn, body: add_profile_case(
         wiring.profiles_ports(conn), actor=ACTOR, **_fields(body, {"harness", "account", "level"}, ("name", "role", "model", "effort")))),
    ("PUT", r"/api/settings/profile/([^/]+)",
     lambda conn, body, name: edit_profile_case(wiring.profiles_ports(conn), name, ACTOR, **_fields(body, _PROFILE_EDIT))),
    ("PUT", r"/api/settings/profile/([^/]+)/position",
     lambda conn, body, name: move_profile_case(
         wiring.profiles_ports(conn), name, _fields(body, set(), ("position",))["position"], ACTOR)),
    ("DELETE", r"/api/settings/profile/([^/]+)",
     lambda conn, body, name: remove_profile_case(wiring.profiles_ports(conn), name, ACTOR)),
    ("POST", r"/api/settings/account/([^/]+)/probe", _refresh),
    ("POST", r"/api/settings/account/([^/]+)/fetch-models", _fetch_models),
]


def _now() -> str:
    return utc_stamp(datetime.now(timezone.utc).isoformat())


class _Server(ThreadingHTTPServer):
    # Non-daemon threads that server_close() joins: it first sets `stopping`, so every SSE loop ends and closes its connection.
    daemon_threads = False
    block_on_close = True
    # On Windows SO_REUSEADDR lets a second server bind a port another one holds, which defeats the fallback;
    # elsewhere it only allows binding a port still in TIME_WAIT, so a restart keeps 8765.
    allow_reuse_address = os.name != "nt"

    def __init__(self, *args, **kwargs):
        self.stopping = threading.Event()
        super().__init__(*args, **kwargs)

    def shutdown(self):
        self.stopping.set()
        super().shutdown()

    def server_close(self):
        self.stopping.set()
        super().server_close()


class _Handler(BaseHTTPRequestHandler):
    server_version = "omi-board"

    def log_message(self, format, *args):   # quiet: the terminal shows only the URL line
        pass

    def __getattr__(self, name):
        if name.startswith("do_"):   # any other method: only GET, and the settings writes in _ROUTES
            return lambda: self._host_ok() and self._send(405, b"method not allowed", "text/plain; charset=utf-8")
        raise AttributeError(name)

    def _host_ok(self) -> bool:
        """Refuse a foreign Host (DNS rebinding: evil.example re-pointed to 127.0.0.1); answer 403 and return False."""
        port = self.server.server_address[1]
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self._send(403, b"forbidden", "text/plain; charset=utf-8")
        return False

    def _send(self, code, body: bytes, ctype, no_store=False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if no_store:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8", no_store=True)

    def do_GET(self):
        if not self._host_ok():
            return
        path = unquote(urlsplit(self.path).path)
        try:
            if path == "/api/board":
                self._json(200, self._read(lambda conn: snapshot_case(wiring.views_ports(conn))))
            elif path.startswith("/api/item/"):
                key = path.removeprefix("/api/item/")
                self._json(200, self._read(lambda conn: item_detail_case(wiring.views_ports(conn), key)))
            elif path == "/api/doc":
                self._json(200, self._read(self._doc))
            elif path == "/api/doc-diff":
                ref = self._query("path")
                self._json(200, {"diff": self._read(lambda conn: diff_doc(wiring.documents_ports(conn, self.server.root), ref))})
            elif path == "/api/settings":
                self._json(200, {**self._read(lambda conn: show_case(wiring.settings_ports(conn), _now())), "csrf": self.server.csrf})
            elif path == "/api/events":
                self._events()
            else:
                self._static(path)
        except BoardError as exc:
            self._json(404, {"error": str(exc)})
        except sqlite3.OperationalError as exc:
            self._json(503, {"error": f"board busy: {exc}"})
        except GONE:
            pass

    def do_POST(self):
        self._write()

    do_PUT = do_DELETE = do_POST

    def _write(self):
        """A settings write: 405 off _ROUTES, then 403/400/413 before anything is read or changed."""
        if not self._host_ok():
            return
        path = unquote(urlsplit(self.path).path)
        route = next(((handler, m.groups()) for method, pattern, handler in _ROUTES
                      if method == self.command and (m := re.fullmatch(pattern, path))), None)
        if route is None:
            self._send(405, b"method not allowed", "text/plain; charset=utf-8")
            return
        port = self.server.server_address[1]
        token = self.headers.get("X-CSRF-Token") or ""
        if (not hmac.compare_digest(token.encode("utf-8"), self.server.csrf.encode("utf-8"))
                or self.headers.get("Origin") not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")):
            self._json(403, {"error": "forbidden"})
            return
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            self._json(400, {"error": "Content-Type must be application/json"})
            return
        length = self.headers.get("Content-Length") or "0"
        if not length.isdecimal():
            self._json(400, {"error": "bad Content-Length"})
            return
        if int(length) > MAX_BODY:
            self.close_connection = True   # the body stays unread
            self._json(413, {"error": f"body over {MAX_BODY} bytes"})
            return
        try:
            raw = self.rfile.read(int(length))
            body = json.loads(raw) if raw.strip() else {}
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except ValueError:   # bad JSON or bad UTF-8
            self._json(400, {"error": "body must be a JSON object"})
            return
        handler, groups = route
        try:
            conn = open_board(self.server.root)
            try:
                if handler is _fetch_models:   # reads only; never holds the write lock while it waits
                    self._json(200, handler(conn, body, *groups))
                    return
                if handler is _refresh:   # commits its own writes; never holds the write lock while it waits
                    handler(conn, body, *groups)
                else:
                    with transaction(conn):
                        handler(conn, body, *groups)
                self._json(200, show_case(wiring.settings_ports(conn), _now()))
            finally:
                conn.close()
        except BoardError as exc:
            self._json(400, {"error": str(exc)})
        except sqlite3.OperationalError as exc:
            self._json(503, {"error": f"board busy: {exc}"})
        except GONE:
            pass
        except Exception as exc:   # never a traceback in the body: it could carry a secret from the request
            frames = traceback.extract_tb(exc.__traceback__)
            # The board's own line that failed, not the stdlib frame (sqlite3, json, mock) that raised.
            where = next((f for f in reversed(frames) if os.path.abspath(f.filename).startswith(_PACKAGE)),
                         frames[-1])
            # The operator's trace: type and the failing line only; the message may hold a secret.
            print(f"omi-board web: {self.command} {path}: {type(exc).__name__} at {where.filename}:{where.lineno}",
                  file=sys.stderr, flush=True)
            self._json(500, {"error": "internal error"})

    def _query(self, name) -> str:
        return parse_qs(urlsplit(self.path).query).get(name, [""])[0]

    def _doc(self, conn):
        ref, version = self._query("path"), self._query("version")
        p = wiring.documents_ports(conn, self.server.root)
        doc = get_doc(p, ref)
        if version:
            if not version.isdigit():
                raise BoardError(f"bad version {version}")
            doc["content"] = version_content(p, ref, int(version))
            doc["version"] = int(version)
        return doc

    def _read(self, fn):
        conn = open_readonly(self.server.root)
        try:
            return fn(conn)
        finally:
            conn.close()

    def _static(self, path):
        try:
            target = (WEB / (path.lstrip("/") or "index.html")).resolve()
            found = target.parent == WEB and target.is_file() and target.suffix in TYPES
        except ValueError:   # an embedded NUL byte (GET /%00)
            found = False
        if not found:
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        self._send(200, target.read_bytes(), f"{TYPES[target.suffix]}; charset=utf-8")

    def _events(self):
        conn = open_readonly(self.server.root)
        try:
            version = conn.execute("PRAGMA data_version").fetchone()[0]   # read before the headers: a busy board
            first = snapshot_case(wiring.views_ports(conn))                                          # still gets do_GET's 503 JSON
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self._stream(conn, version, first)
        finally:
            conn.close()

    def _stream(self, conn, version, first):
        """Headers are out: from here an error ends the stream instead of writing a second status line."""
        try:
            self._push(first)
            last = time.monotonic()
            while not self.server.stopping.wait(POLL_SECONDS):
                try:
                    now_version = conn.execute("PRAGMA data_version").fetchone()[0]
                    if now_version != version:
                        self._push(snapshot_case(wiring.views_ports(conn)))
                        version, last = now_version, time.monotonic()   # only after a send: a failed tick retries
                except sqlite3.OperationalError:
                    pass
                if time.monotonic() - last >= PING_SECONDS:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    last = time.monotonic()
        except (*GONE, sqlite3.Error, BoardError):
            pass

    def _push(self, data):
        self.wfile.write(f"event: board\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8"))
        self.wfile.flush()


def _poll_tick(conn, last_try: dict[str, str]) -> None:
    """Refresh every due account, one at a time. A failed read (BoardError on the account's `last_error`, or any
    unexpected error such as a broken HTTP answer) waits a full interval (`last_try`); a locked board tries nothing
    more this tick and the next tick asks again."""
    for name in quota_due.due(wiring.quota_ports(conn), _now(), last_try):
        tried = _now()
        try:
            quota_refresh.refresh(wiring.quota_ports(conn), name, ACTOR, tried)
        except sqlite3.OperationalError:
            raise
        except Exception:   # never logged: the message may hold a secret
            pass
        last_try[name] = tried


def _poll(server) -> None:
    """The `quota-poller` thread: a tick every POLLER_SECONDS (the first one after a wait) until the server stops.
    Any error costs one tick, never the thread: the connection is dropped and the next tick opens a new one."""
    conn, last_try = None, {}
    try:
        while not server.stopping.wait(POLLER_SECONDS):
            try:
                conn = conn or open_board(server.root)
                _poll_tick(conn, last_try)
            except Exception:   # a locked board, a board that fails to open, anything unexpected
                if conn is not None:
                    conn.close()
                conn = None
    finally:
        if conn is not None:
            conn.close()


def make_server(root: Path, port: int = 8765) -> ThreadingHTTPServer:
    """Bind 127.0.0.1 on the first free port of port..port+9 (0 = any free port); BoardError when there is no board."""
    open_readonly(root).close()
    for candidate in [0] if port == 0 else range(port, port + PORT_TRIES):
        try:
            server = _Server((HOST, candidate), _Handler)
        except OSError:
            continue
        server.root = Path(root)
        server.csrf = secrets.token_urlsafe(32)
        threading.Thread(target=_poll, args=(server,), name="quota-poller", daemon=True).start()
        return server
    raise BoardError(f"ports {port}-{port + PORT_TRIES - 1} are busy")


def serve(root: Path, port: int, open_browser: bool) -> None:
    open_readonly(root).close()          # no board: the standard error, never a new board
    open_board(root).close()       # migrate once (a board from an older omi-board) before serving read-only
    server = make_server(root, port)
    url = f"http://{HOST}:{server.server_address[1]}/"
    print(f"omi-board web: {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
