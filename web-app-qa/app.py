"""Local synthetic ticket API QA fixture; never expose this demo to the internet."""
from __future__ import annotations
import json
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from threading import Lock

FIXTURE_TOKENS = {
    "alpha-agent-demo": ("alpha", "agent"),
    "alpha-viewer-demo": ("alpha", "viewer"),
    "bravo-agent-demo": ("bravo", "agent"),
}
MAX_BODY_BYTES = 2048
MAX_NOTE_LENGTH = 200
@dataclass(frozen=True)
class Principal:
    tenant: str
    role: str

class Fixture:
    def __init__(self, mode: str):
        if mode not in {"baseline", "corrected"}:
            raise ValueError("unknown mode")
        self.mode = mode
        self.lock = Lock()
        self.tickets = {
            "A101": {"tenant": "alpha", "subject": "Printer setup", "notes": []},
            "B201": {"tenant": "bravo", "subject": "New account", "notes": []},
        }

    def principal(self, authorization):
        if not authorization or not authorization.startswith("Bearer "):
            return None
        claims = FIXTURE_TOKENS.get(authorization.removeprefix("Bearer "))
        return Principal(*claims) if claims else None

    def handle(self, method, path, headers, body):
        principal = self.principal(headers.get("Authorization"))
        if principal is None:
            return 401, {"error": "unauthorized"}
        parts = urlsplit(path).path.strip("/").split("/")
        if len(parts) not in (2, 3) or parts[0] != "tickets":
            return 404, {"error": "not_found"}
        ticket_id = parts[1]
        with self.lock:
            ticket = self.tickets.get(ticket_id)
            if ticket is None:
                return 404, {"error": "not_found"}
            fixed = self.mode == "corrected"
            if fixed and ticket["tenant"] != principal.tenant:
                # Unknown and foreign objects intentionally have the same response.
                return 404, {"error": "not_found"}
            if method == "GET" and len(parts) == 2:
                return 200, {"id": ticket_id, "subject": ticket["subject"], "notes": ticket["notes"].copy()}
            if method != "POST" or parts[2:] != ["notes"]:
                return 404, {"error": "not_found"}
            if fixed and principal.role != "agent":
                return 403, {"error": "forbidden"}
            if fixed and headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                return 415, {"error": "unsupported_media_type"}
            if fixed and len(body) > MAX_BODY_BYTES:
                return 413, {"error": "body_too_large"}
            try:
                payload = json.loads(body)
            except (ValueError, UnicodeDecodeError):
                return 400, {"error": "invalid_json"}
            if not isinstance(payload, dict):
                return 400, {"error": "invalid_note"}
            note = payload.get("note")
            if fixed and (set(payload) != {"note"} or not isinstance(note, str) or
                          not 1 <= len(note.strip()) <= MAX_NOTE_LENGTH):
                return 400, {"error": "invalid_note"}
            ticket["notes"].append(note.strip() if fixed else note)
            return 201, {"id": ticket_id, "note_count": len(ticket["notes"])}

def make_server(mode: str, address=("127.0.0.1", 0)):
    state = Fixture(mode)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            self.respond(b"")
        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 0:
                    raise ValueError("negative")
            except ValueError:
                self.send_json(400, {"error": "invalid_length"})
                return
            # Bound transport reads. Baseline also bounded; its vulnerability is
            # lack of schema/field enforcement, not unbounded resource use.
            if length > MAX_BODY_BYTES:
                self.send_json(413, {"error": "body_too_large"})
                return
            self.respond(self.rfile.read(length))
        def respond(self, body):
            status, payload = state.handle(self.command, self.path, self.headers, body)
            self.send_json(status, payload)
        def send_json(self, status, payload):
            data = json.dumps(payload, separators=(",", ":")).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    return ThreadingHTTPServer(address, Handler)

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["baseline", "corrected"], default="corrected")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1–65535")
    server = make_server(args.mode, ("127.0.0.1", args.port))
    print(f"Local {args.mode} fixture listening on http://127.0.0.1:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
