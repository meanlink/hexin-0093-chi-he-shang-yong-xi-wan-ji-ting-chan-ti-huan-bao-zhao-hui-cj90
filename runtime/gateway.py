"""Forward bounded JSON traffic to the configured local upstream."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os


class Proxy(BaseHTTPRequestHandler):
    def forward(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if length < 0 or length > 256 * 1024 or not self.path.startswith("/") or self.path.startswith("//"):
            self.send_error(413)
            return
        upstream = HTTPConnection(os.environ.get("UPSTREAM_HOST", "api"), 8000, timeout=12)
        headers = {
            name: self.headers[name] for name in ("Authorization", "Content-Type", "Idempotency-Key")
            if name in self.headers
        }
        try:
            upstream.request(self.command, self.path, body=self.rfile.read(length) if length else None, headers=headers)
            response = upstream.getresponse()
            body = response.read()
            self.send_response(response.status)
            self.send_header("Content-Type", response.getheader("Content-Type", "application/json"))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            self.send_error(502)
        finally:
            upstream.close()

    def do_GET(self):
        self.forward()

    def do_POST(self):
        self.forward()


def serve():
    server = ThreadingHTTPServer(("0.0.0.0", 8000), Proxy)
    server.daemon_threads = True
    with server:
        server.serve_forever()
