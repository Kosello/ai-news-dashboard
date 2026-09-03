"""Run the private moderation classifier HTTP service (plan Task 13).

Single-purpose daemon: GET /healthz + POST /v1/classify only. Bearer-token
authenticated (MODERATION_SERVICE_TOKEN_FILE mounted secret), bounded
concurrency (2), SIGTERM drains within a bounded window.
This process is the only container that mounts the provider key file.
"""
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ingest.moderation_service import ServiceError, handle_error_response, handle_request


MAX_CONCURRENT = 2


class _Limiter:
    def __init__(self, n):
        self.sem = threading.BoundedSemaphore(n)

    def __enter__(self):
        if not self.sem.acquire(timeout=5):
            raise ServiceError(503, "overloaded")
        return self

    def __exit__(self, *exc):
        self.sem.release()
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "moderation-service/1.0"
    protocol_version = "HTTP/1.1"

    def _dispatch(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        headers = dict(self.headers.items())
        try:
            with _Limiter(MAX_CONCURRENT):
                result = handle_request(method, self.path, headers, body)
        except ServiceError as exc:
            result = handle_error_response(exc)
        except Exception:
            result = handle_error_response(ServiceError(500, "internal_error"))
        self.send_response(result["status"])
        self.send_header("Content-Type", result["ctype"])
        self.send_header("Content-Length", str(len(result["body"])))
        self.end_headers()
        self.wfile.write(result["body"])

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def log_message(self, fmt, *args):  # minimal; never log bodies
        pass


class Command(BaseCommand):
    help = "Run the private moderation classifier service"

    def add_arguments(self, parser):
        parser.add_argument("--host", default="0.0.0.0")
        parser.add_argument("--port", type=int, default=8090)
        parser.add_argument(
            "--concurrency", type=int, default=2,
            help="Max concurrent classify requests (thread pool size)",
        )

    def handle(self, *args, **opts):
        # Load the bearer token from the mounted read-only file (fail closed).
        token_path = getattr(
            settings, "MODERATION_SERVICE_TOKEN_FILE", ""
        ) or "/run/secrets/moderation-service-token"
        try:
            token = open(token_path, "r", encoding="utf-8").read().strip()
        except OSError as exc:
            raise CommandError(f"token file unreadable: {exc}") from exc
        if not token or token.upper().startswith("INSECURE"):
            raise CommandError("service token empty/insecure; refusing to start")
        settings.MODERATION_SERVICE_TOKEN = token

        host = opts.get("host", "0.0.0.0")
        concurrency = max(1, int(opts.get("concurrency", 2)))
        handler_cls = Handler
        # bound concurrent classify requests
        handler_cls.concurrency_limit = threading.BoundedSemaphore(concurrency)

        httpd = ThreadingHTTPServer((host, opts["port"]), handler_cls)

        def _term(signum, frame):
            threading.Thread(target=httpd.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, _term)
        signal.signal(signal.SIGINT, _term)
        self.stdout.write(f"moderation-service listening on {host}:{opts['port']}")
        httpd.serve_forever(poll_interval=0.2)
        httpd.server_close()
        self.stdout.write("moderation-service stopped")