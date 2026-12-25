"""Black-box local HTTP tests; no external connections."""
from http.client import HTTPConnection
import json
import threading
import unittest
from app import make_server

ALPHA = "alpha-agent-demo"
VIEWER = "alpha-viewer-demo"
BRAVO = "bravo-agent-demo"

class HTTPFixture(unittest.TestCase):
    mode = None
    def setUp(self):
        self.server = make_server(self.mode)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, token=ALPHA, payload=None, raw=None, content_type="application/json", extra_headers=None):
        body = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
        headers = {"Content-Type": content_type}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        headers.update(extra_headers or {})
        conn = HTTPConnection(*self.server.server_address, timeout=2)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def notes(self, ticket="A101", token=ALPHA):
        status, result = self.call("GET", f"/tickets/{ticket}", token=token)
        self.assertEqual(status, 200)
        return result["notes"]

class BaselineReproductions(HTTPFixture):
    mode = "baseline"
    def test_01_foreign_ticket_exposed(self):
        status, data = self.call("GET", "/tickets/B201")
        self.assertEqual((status, data["subject"]), (200, "New account"))

    def test_02_foreign_ticket_changed(self):
        result = self.call("POST", "/tickets/B201/notes", payload={"note": "Unauthorized update"})
        self.assertEqual(result[0], 201)
        self.assertEqual(self.notes("B201", BRAVO), ["Unauthorized update"])

    def test_03_viewer_can_write(self):
        status, _ = self.call("POST", "/tickets/A101/notes", token=VIEWER, payload={"note": "Role violation"})
        self.assertEqual(status, 201)
        self.assertEqual(self.notes(), ["Role violation"])

    def test_04_blank_note_accepted(self):
        status, _ = self.call("POST", "/tickets/A101/notes", payload={"note": "   "})
        self.assertEqual(status, 201)
        self.assertEqual(self.notes(), ["   "])

class CorrectedRegression(HTTPFixture):
    mode = "corrected"
    def test_01_own_ticket_read(self):
        status, data = self.call("GET", "/tickets/A101")
        self.assertEqual((status, data["subject"]), (200, "Printer setup"))

    def test_02_other_tenant_reads_own_ticket(self):
        status, data = self.call("GET", "/tickets/B201", token=BRAVO)
        self.assertEqual((status, data["subject"]), (200, "New account"))

    def test_03_foreign_ticket_indistinguishable_from_missing(self):
        hidden = self.call("GET", "/tickets/B201")
        absent = self.call("GET", "/tickets/Z999")
        self.assertEqual(hidden, (404, {"error": "not_found"}))
        self.assertEqual(hidden, absent)

    def test_04_foreign_ticket_mutation_denied(self):
        self.assertEqual(self.call("POST", "/tickets/B201/notes", payload={"note": "Unauthorized update"})[0], 404)
        self.assertEqual(self.notes("B201", BRAVO), [])

    def test_05_reverse_tenant_foreign_read_denied(self):
        self.assertEqual(self.call("GET", "/tickets/A101", token=BRAVO)[0], 404)

    def test_06_viewer_own_read_allowed(self):
        self.assertEqual(self.call("GET", "/tickets/A101", token=VIEWER)[0], 200)

    def test_07_viewer_write_denied_no_mutation(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", token=VIEWER, payload={"note": "Role violation"})[0], 403)
        self.assertEqual(self.notes(), [])

    def test_08_client_supplied_headers_cannot_override_tenant(self):
        self.assertEqual(self.call("GET", "/tickets/B201", extra_headers={"X-Tenant": "bravo"})[0], 404)

    def test_09_client_supplied_role_cannot_upgrade_viewer(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", token=VIEWER, payload={"note": "forged"}, extra_headers={"X-Role": "agent"})[0], 403)
        self.assertEqual(self.notes(), [])

    def test_10_missing_bearer_denied(self):
        self.assertEqual(self.call("GET", "/tickets/A101", token=None), (401, {"error": "unauthorized"}))

    def test_11_invalid_bearer_denied(self):
        self.assertEqual(self.call("GET", "/tickets/A101", token="not-a-token"), (401, {"error": "unauthorized"}))

    def test_12_valid_note_added_to_owned_ticket(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", payload={"note": "  Rechecked printer  "}), (201, {"id": "A101", "note_count": 1}))
        self.assertEqual(self.notes(), ["Rechecked printer"])
        self.assertEqual(self.notes("B201", BRAVO), [])

    def test_13_blank_note_denied_no_mutation(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", payload={"note": "  "})[0], 400)
        self.assertEqual(self.notes(), [])

    def test_14_wrong_note_type_denied_no_mutation(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", payload={"note": 12})[0], 400)
        self.assertEqual(self.notes(), [])

    def test_15_malformed_json_denied_no_mutation(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", raw=b'{"note":')[0], 400)
        self.assertEqual(self.notes(), [])

    def test_16_extra_claim_fields_rejected(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", payload={"note": "extra", "tenant": "bravo", "role": "agent"})[0], 400)
        self.assertEqual(self.notes(), [])

    def test_17_wrong_media_type_rejected(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", payload={"note": "wrong type"}, content_type="text/plain")[0], 415)
        self.assertEqual(self.notes(), [])

    def test_18_overlong_note_denied(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", payload={"note": "a"*201})[0], 400)
        self.assertEqual(self.notes(), [])

    def test_19_oversized_body_denied(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", payload={"note": "a"*2050})[0], 413)
        self.assertEqual(self.notes(), [])

    def test_20_nonobject_json_denied(self):
        self.assertEqual(self.call("POST", "/tickets/A101/notes", raw=b'[]')[0], 400)
        self.assertEqual(self.notes(), [])

if __name__ == "__main__":
    unittest.main(verbosity=2)
