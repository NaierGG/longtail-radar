"""The dashboard and the JSON API, on the standard library alone.

    python -m radar serve --port 8787
    curl localhost:8787/api/board.json | jq '.model.verdicts'
    curl localhost:8787/api/brief.md

The server is read-only: it serves the last run's artefacts. Running a scan is the CLI's job, so a
web request can never spend an API key or change the board under a reader's feet.
"""

from __future__ import annotations

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

CSP = "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; script-src 'self'"


class Handler(BaseHTTPRequestHandler):
    server_version = "LongTailRadar/1.0"
    out_dir: Path = Path("out")
    web_dir: Path = Path("web")

    def log_message(self, fmt: str, *args) -> None:  # quieter than the default
        print(f"{self.address_string()} {fmt % args}")

    # ------------------------------------------------------------------ helpers

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(body)))
        self.send_header("content-security-policy", CSP)
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: object, status: int = 200) -> None:
        self._send(json.dumps(payload, ensure_ascii=False, indent=2).encode(), "application/json; charset=utf-8", status)

    def _board(self) -> dict | None:
        path = self.out_dir / "board.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return None

    # -------------------------------------------------------------------- routes

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        route = urlparse(self.path).path
        if route in ("/", "/index.html"):
            return self._static("index.html")
        if route == "/api/health":
            return self._json({"ok": True, "board": (self.out_dir / "board.json").exists()})
        if route == "/api/board.json":
            board = self._board()
            return self._json(board) if board else self._json({"error": "no run yet: python -m radar scan"}, 404)
        if route == "/api/brief.md":
            path = self.out_dir / "brief.md"
            if not path.exists():
                return self._send("No brief yet — run `python -m radar scan`.".encode(), "text/plain; charset=utf-8", 404)
            return self._send(path.read_bytes(), "text/markdown; charset=utf-8")
        if route.startswith("/api/coin/"):
            return self._coin(unquote(route[len("/api/coin/"):]))
        if route.startswith("/api/"):
            return self._json({"error": "unknown endpoint"}, 404)
        return self._static(unquote(route.lstrip("/")))

    def _coin(self, needle: str) -> None:
        board = self._board()
        if not board:
            return self._json({"error": "no run yet"}, 404)
        low = needle.lower()
        for row in board["rows"]:
            if low in (row["coin_id"].lower(), row["symbol"].lower(), (row["mint"] or "").lower()):
                return self._json(row)
        return self._json({"error": f"{needle} is not on the board"}, 404)

    def _static(self, relative: str) -> None:
        target = (self.web_dir / relative).resolve()
        try:
            target.relative_to(self.web_dir.resolve())
        except ValueError:
            return self._send(b"forbidden", "text/plain", 403)
        if not target.exists() or not target.is_file():
            return self._send(b"not found", "text/plain", 404)
        guessed = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if guessed.startswith("text/") or guessed in ("application/javascript", "text/css"):
            guessed += "; charset=utf-8"
        return self._send(target.read_bytes(), guessed)


def serve(host: str = "127.0.0.1", port: int = 8787, out_dir: str = "out", data_dir: str = "data",
          policy_path: str | None = None) -> int:
    root = Path(__file__).resolve().parents[1]
    Handler.out_dir = Path(out_dir) if Path(out_dir).is_absolute() else root / out_dir
    Handler.web_dir = root / "web"
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"LongTail Radar on http://{host}:{port}  (board: {Handler.out_dir / 'board.json'})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        server.server_close()
    return 0
