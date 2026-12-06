"""Read-only web view of the board: static page, JSON snapshot, and SSE pushes when board.db changes.

Binds 127.0.0.1 only; GET only. Every request opens its own read-only connection (web_data.open_readonly).
"""
import json
import os
import sqlite3
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import documents, store
from .store import BoardError
from .web_data import item_detail, open_readonly, snapshot

WEB = (Path(__file__).resolve().parent / "web")
HOST = "127.0.0.1"
PORT_TRIES = 10
POLL_SECONDS = 0.5
PING_SECONDS = 15
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}
GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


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
        if name.startswith("do_"):   # any method but GET: the page never writes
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
                self._json(200, self._read(snapshot))
            elif path.startswith("/api/item/"):
                key = path.removeprefix("/api/item/")
                self._json(200, self._read(lambda conn: item_detail(conn, key)))
            elif path == "/api/doc":
                self._json(200, self._read(self._doc))
            elif path == "/api/doc-diff":
                ref = self._query("path")
                self._json(200, {"diff": self._read(lambda conn: documents.diff(conn, ref))})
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

    def _query(self, name) -> str:
        return parse_qs(urlsplit(self.path).query).get(name, [""])[0]

    def _doc(self, conn):
        ref, version = self._query("path"), self._query("version")
        doc = documents.get_doc(conn, ref)
        if version:
            if not version.isdigit():
                raise BoardError(f"bad version {version}")
            doc["content"] = documents.version_content(conn, ref, int(version))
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
            first = snapshot(conn)                                          # still gets do_GET's 503 JSON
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
                        self._push(snapshot(conn))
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


def make_server(root: Path, port: int = 8765) -> ThreadingHTTPServer:
    """Bind 127.0.0.1 on the first free port of port..port+9 (0 = any free port); BoardError when there is no board."""
    open_readonly(root).close()
    for candidate in [0] if port == 0 else range(port, port + PORT_TRIES):
        try:
            server = _Server((HOST, candidate), _Handler)
        except OSError:
            continue
        server.root = Path(root)
        return server
    raise BoardError(f"ports {port}-{port + PORT_TRIES - 1} are busy")


def serve(root: Path, port: int, open_browser: bool) -> None:
    open_readonly(root).close()          # no board: the standard error, never a new board
    store.open_board(root).close()       # migrate once (a board from an older omi-board) before serving read-only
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
