"""Stdlib HTTP server: static UI from web/static plus ``POST /api``.

Run with ``python3 -B -m web.server [--host HOST] [--port PORT]``.
"""
import argparse
import functools
import json
import os
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from api.gateway import dispatch
from api.sessions import resolve_owner

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_BODY_BYTES = 64 * 1024

ERROR_STATUS = {
    "unauthorized": HTTPStatus.UNAUTHORIZED,
    "invalid_json": HTTPStatus.BAD_REQUEST,
    "invalid_request": HTTPStatus.BAD_REQUEST,
    "unknown_event": HTTPStatus.NOT_FOUND,
    "not_found": HTTPStatus.NOT_FOUND,
    "method_not_allowed": HTTPStatus.METHOD_NOT_ALLOWED,
    "payload_too_large": HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
    "unsupported_media_type": HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
    "insufficient_stock": HTTPStatus.CONFLICT,
    "invalid_state": HTTPStatus.CONFLICT,
    "idempotency_conflict": HTTPStatus.CONFLICT,
    "internal_error": HTTPStatus.INTERNAL_SERVER_ERROR,
}


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


class AppHandler(SimpleHTTPRequestHandler):
    # Socket read deadline so stalled or incomplete requests release their worker.
    timeout = 15
    server_version = "FidgetLab/1.0"
    quiet = False

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(HTTPStatus.NOT_FOUND, "File not found")
        return None

    def do_GET(self):
        if self._is_api_path():
            return self._send_json(_error("method_not_allowed", "use POST /api"), allow="POST")
        return super().do_GET()

    def do_HEAD(self):
        if self._is_api_path():
            return self._send_json(_error("method_not_allowed", "use POST /api"), allow="POST")
        return super().do_HEAD()

    def do_POST(self):
        if not self._is_api_path():
            return self._send_json(_error("not_found", f"no endpoint at {self.path}"))
        self._send_json(self._handle_api())

    def _is_api_path(self):
        return self.path.split("?", 1)[0] == "/api"

    def _handle_api(self):
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return _error("unsupported_media_type", "Content-Type must be application/json")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return _error("invalid_request", "Content-Length header is required")
        if length < 0:
            return _error("invalid_request", "Content-Length must not be negative")
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            return _error("payload_too_large", f"request body must be at most {MAX_BODY_BYTES} bytes")
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _error("invalid_json", "request body must be valid UTF-8 JSON")
        if not isinstance(body, dict):
            return _error("invalid_request", "request body must be a JSON object")
        unknown = sorted(set(body) - {"event", "data"})
        if unknown:
            return _error("invalid_request", f"unexpected top-level field(s): {', '.join(unknown)}")
        if "event" not in body:
            return _error("invalid_request", "event is required")
        owner = resolve_owner(self.headers.get_all("Authorization", []))
        return dispatch(body["event"], body.get("data"), caller=owner)

    def _send_json(self, payload, allow=None):
        status = HTTPStatus.OK if payload["ok"] else ERROR_STATUS.get(
            payload["error"]["code"], HTTPStatus.BAD_REQUEST
        )
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        if status == HTTPStatus.UNAUTHORIZED:
            self.send_header("WWW-Authenticate", "Bearer")
        if allow:
            self.send_header("Allow", allow)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(encoded)

    def log_message(self, format, *args):
        if not self.quiet:
            super().log_message(format, *args)


def make_server(host="127.0.0.1", port=8000, quiet=False):
    handler = functools.partial(
        type("Handler", (AppHandler,), {"quiet": quiet}), directory=STATIC_DIR
    )
    return ThreadingHTTPServer((host, port), handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Serve the fidget-toy ordering app.")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args(argv)
    server = make_server(args.host, args.port)
    host, port = server.server_address[:2]
    print(f"Fidget Lab running at http://{host}:{port}/  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
