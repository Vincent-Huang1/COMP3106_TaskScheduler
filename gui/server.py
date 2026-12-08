# A small local HTTP server for the demo GUI, standard library only.
#
#   GET  /                 the app (gui/static/index.html)
#   GET  /static/...       its CSS and JavaScript
#   GET  /api/meta         constants and presets
#   POST /api/<endpoint>   JSON in, JSON out (see gui/api.py)
#
# It listens on 127.0.0.1 only. Requests run on their own threads, so a long
# A* run never stops the page from loading or other requests from answering.

import json
import mimetypes
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gui import api

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_BODY = 1_000_000


class Handler(BaseHTTPRequestHandler):
    server_version = "SchedulerDemo/1.0"

    def log_message(self, format, *args):
        if self.server.verbose:
            super().log_message(format, *args)

    def send_json(self, status, payload):
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"

        if path.endswith(".js"):
            content_type = "text/javascript"

        with open(path, "rb") as file:
            body = file.read()

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    # Resolves a URL path inside gui/static, refusing anything outside it
    def static_path(self, url_path):
        relative = url_path.lstrip("/") or "index.html"
        path = os.path.realpath(os.path.join(STATIC, relative))

        if not path.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(path):
            return None

        return path

    def do_GET(self):
        url_path = self.path.split("?", 1)[0]

        if url_path == "/api/meta":
            self.send_json(200, api.meta())
            return

        if url_path in ("/", "/index.html"):
            self.send_file(os.path.join(STATIC, "index.html"))
            return

        if url_path.startswith("/static/"):
            path = self.static_path(url_path[len("/static/"):])

            if path:
                self.send_file(path)
                return

        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        url_path = self.path.split("?", 1)[0]
        name = url_path[len("/api/"):] if url_path.startswith("/api/") else None
        endpoint = api.ENDPOINTS.get(name)

        if endpoint is None:
            self.send_json(404, {"error": "unknown endpoint"})
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)

            if length > MAX_BODY:
                raise ValueError("request too large")

            request = json.loads(self.rfile.read(length) or b"{}")

            if not isinstance(request, dict):
                raise ValueError("request body must be a JSON object")
        except (ValueError, json.JSONDecodeError) as error:
            self.send_json(400, {"error": str(error)})
            return

        try:
            self.send_json(200, endpoint(request))
        except ValueError as error:
            # Invalid input, e.g. a past or duplicate interruption slot
            self.send_json(400, {"error": str(error)})
        except Exception as error:  # reported to the page, never hidden
            traceback.print_exc()
            self.send_json(500, {"error": f"{type(error).__name__}: {error}"})


def create_server(port=8765, verbose=False):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.verbose = verbose

    return server
