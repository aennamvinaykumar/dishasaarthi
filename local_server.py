"""Local HTTP server for the DishaSaarthi MVP (serves frontend + /api/analyze)."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.engine.cascade import analyze_trip

FRONTEND_FILE = Path(__file__).parent / "frontend" / "index.html"


class DishaHandler(BaseHTTPRequestHandler):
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
            trip_id = qs.get("trip_id", ["delhi-kanpur-varanasi"])[0]
            delay = int(qs.get("delay", ["0"])[0])
            transfer = int(qs.get("transfer", ["35"])[0])
            result = analyze_trip(
                trip_id=trip_id,
                delay_minutes=delay,
                transfer_time_min=transfer,
            )
            payload = json.dumps(result).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        self.send_response(404)
        self.end_headers()


if __name__ == "__main__":
    import os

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
    server.serve_forever()
