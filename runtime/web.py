"""Threaded standard-library HTTP transport for JSON commands."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from urllib.parse import unquote, urlsplit

from runtime import auth, dispatch, storage
from runtime.errors import BusinessError

MAX_BODY = 256 * 1024
LOG = logging.getLogger(__name__)


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, value):
        payload = dispatch.canonical(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def read_json(self):
        try:
            size = int(self.headers.get("Content-Length", -1))
        except ValueError:
            raise BusinessError("Invalid Content-Length", 400) from None
        if not 0 <= size <= MAX_BODY:
            raise BusinessError("Request length is missing or exceeds limit", 413)
        try:
            return json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError):
            raise BusinessError("Malformed JSON", 400) from None

    def route(self, method):
        path = urlsplit(self.path).path
        if method == "GET" and path == "/health":
            with storage.transaction(write=False) as conn:
                conn.execute("SELECT 1 FROM service_metadata LIMIT 1").fetchone()
            return {"status": "ok"}
        if method == "POST" and path == "/session":
            data = self.read_json()
            if not isinstance(data, dict):
                raise BusinessError("Session input must be an object", 400)
            return auth.sign_in(data)
        role = auth.identify(self.headers.get("Authorization"))
        if method == "GET" and path == "/commands":
            return {"commands": dispatch.list_for(role)}
        fields = path.split("/")
        if method != "POST" or len(fields) != 3 or fields[1] != "commands":
            raise BusinessError("Resource not found", 404)
        return dispatch.invoke(unquote(fields[2]), self.read_json(), role, request_key=self.headers.get("Idempotency-Key"))

    def do_GET(self):
        self.respond("GET")

    def do_POST(self):
        self.respond("POST")

    def respond(self, method):
        try:
            result = self.route(method)
            self.send_json(200, result)
        except BusinessError as error:
            self.send_json(error.status, error.payload())
        except (KeyError, TypeError, ValueError):
            self.send_json(400, {"error": "invalid_input", "detail": "Command fields are missing or invalid"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            LOG.exception("Request could not be served")
            self.send_json(500, {"error": "internal", "detail": "Service could not complete the command"})

    def log_message(self, pattern, *args):
        LOG.info("%s %s", self.client_address[0], pattern % args)


def serve(host="0.0.0.0", port=None):
    server = ThreadingHTTPServer((host, port or int(os.environ.get("PORT", "8000"))), Handler)
    server.daemon_threads = True
    with server:
        server.serve_forever()
