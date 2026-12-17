"""Local HTTP server for the DishaSaarthi MVP (serves frontend + /api/analyze)."""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.engine.cascade import (
    InvalidParameterError,
    TripNotFoundError,
    analyze_trip,
    build_trip_pack,
    export_fixtures,
    parse_int_param,
)

FRONTEND_DIR = Path(__file__).parent / "frontend"
FRONTEND_FILE = FRONTEND_DIR / "index.html"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".png": "image/png",
}


def _send_bytes(handler: "DishaHandler", payload: bytes, content_type: str, status: int = 200) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Content-Length", str(len(payload)))
    handler.end_headers()
    handler.wfile.write(payload)


def _send_json(handler: "DishaHandler", body, status: int = 200) -> None:
    _send_bytes(handler, json.dumps(body).encode("utf-8"), "application/json", status)


class DishaHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        # Quiet by default: the built-in per-request log floods the terminal
        # because the PWA page fetches manifest, icons, scripts, and the API.
        # Set DISHA_VERBOSE=1 to restore request logging while developing.
        if os.environ.get("DISHA_VERBOSE"):
            super().log_message(format, *args)
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            html = FRONTEND_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if parsed.path == "/api/analyze":
            qs = parse_qs(parsed.query)
            trip_id = (qs.get("trip_id", ["delhi-kanpur-varanasi"])[0]).strip() or "delhi-kanpur-varanasi"
            try:
                delay = parse_int_param("delay", (qs.get("delay", ["0"])[0]), default=0)
                transfer = parse_int_param(
                    "transfer", (qs.get("transfer", ["35"])[0]), default=35,
                    min_value=0, max_value=240,
                )
                result = analyze_trip(
                    trip_id=trip_id,
                    delay_minutes=delay,
                    transfer_time_min=transfer,
                )
            except (TripNotFoundError, InvalidParameterError) as exc:
                error_payload = json.dumps(
                    {"error": str(exc), "error_code": "invalid_request", "service": "DishaSaarthi"}
                ).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(error_payload)))
                self.end_headers()
                self.wfile.write(error_payload)
                return
            payload = json.dumps(result).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if parsed.path == "/api/pack":
            qs = parse_qs(parsed.query)
            pack_trip_id = (qs.get("trip_id", ["delhi-kanpur-varanasi"])[0]).strip() or "delhi-kanpur-varanasi"
            try:
                pack = build_trip_pack(pack_trip_id)
            except TripNotFoundError as exc:
                _send_json(self, {"error": str(exc), "error_code": "trip_not_found", "service": "DishaSaarthi"}, status=400)
                return
            _send_json(self, pack)
            return

        if parsed.path == "/api/fixtures":
            _send_json(self, export_fixtures())
            return

        static_path = self._resolve_static(parsed.path)
        if static_path is not None:
            ext = static_path.suffix.lower()
            _send_bytes(self, static_path.read_bytes(), CONTENT_TYPES.get(ext, "application/octet-stream"))
            return

        self.send_response(404)
        self.end_headers()

    def _resolve_static(self, request_path: str) -> Path | None:
        if request_path in ("/", "/index.html"):
            return FRONTEND_FILE
        candidates = {
            "/manifest.webmanifest": FRONTEND_DIR / "manifest.webmanifest",
            "/sw.js": FRONTEND_DIR / "sw.js",
            "/offlineEngine.js": FRONTEND_DIR / "offlineEngine.js",
            "/store.js": FRONTEND_DIR / "store.js",
        }
        if request_path in candidates:
            target = candidates[request_path]
            return target if target.exists() else None
        if request_path.startswith("/icons/"):
            target = (FRONTEND_DIR / "icons" / request_path[len("/icons/"):]).resolve()
            icons_dir = (FRONTEND_DIR / "icons").resolve()
            if icons_dir in target.parents and target.suffix.lower() == ".png" and target.exists():
                return target
        return None


if __name__ == "__main__":
    preferred_port = int(os.environ.get("PORT", "8000"))
    server = None
    for port in (preferred_port, 8085, 8765, 5050, 0):
        try:
            server = HTTPServer(("127.0.0.1", port), DishaHandler)
            break
        except OSError:
            continue

    if server is None:
        raise RuntimeError("Could not bind to any local port.")

    actual_port = server.server_address[1]
    print(f"DishaSaarthi MVP running at http://127.0.0.1:{actual_port}")
    print("Request logging is off. Set DISHA_VERBOSE=1 to enable it.")
    server.serve_forever()
