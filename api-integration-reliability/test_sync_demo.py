import sqlite3
import tempfile
import unittest
from pathlib import Path

from sync_demo import (
    START, CursorError, DataConflict, Event, HttpError, IntegrationError,
    MockSupplierAPI, Page, RetryExhausted, baseline_append_pages,
    baseline_first_page_only, connect, demo_pages, sync,
)


class BaselineFaultReproductions(unittest.TestCase):
    def test_baseline_first_page_drops_two_unique_events(self):
        rows = baseline_first_page_only(MockSupplierAPI(demo_pages()))
        self.assertEqual({row.event_id for row in rows}, {"e1", "e2"})

    def test_baseline_raw_append_duplicates_event(self):
        rows = baseline_append_pages(MockSupplierAPI(demo_pages()))
        self.assertEqual(len(rows), 5)
        self.assertEqual(len({row.event_id for row in rows}), 4)

    def test_baseline_rate_limit_aborts_sync(self):
        api = MockSupplierAPI(demo_pages(), {"page-2": [HttpError(429, 2)]})
        with self.assertRaises(HttpError):
            baseline_append_pages(api)
        self.assertEqual(api.calls, [START, "page-2"])


class CorrectedBehavior(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        self.waits = []
        self.pages = demo_pages()

    def run_sync(self, api=None, **kwargs):
        if api is None:
            api = MockSupplierAPI(self.pages)
        return sync(self.db, api, sleep=self.waits.append, **kwargs)

    def checkpoint(self):
        return self.db.execute("SELECT cursor,finished FROM checkpoint").fetchone()

    def event_ids(self):
        return [row[0] for row in self.db.execute("SELECT event_id FROM fulfillment_events ORDER BY event_id")]

    def test_01_pagination_and_dedup(self):
        report = self.run_sync()
        self.assertEqual(report, {"inserted": 4, "duplicates": 1, "pages": 3, "finished": True})
        self.assertEqual(self.event_ids(), ["e1", "e2", "e3", "e4"])
        self.assertEqual(self.checkpoint(), (None, 1))

    def test_02_rate_limit_and_timeout_recover(self):
        api = MockSupplierAPI(self.pages, {"page-2": [HttpError(429, 2), TimeoutError()]})
        self.run_sync(api)
        self.assertEqual(api.calls, [START, "page-2", "page-2", "page-2", "page-3"])
        self.assertEqual(self.waits, [2, 2])
        self.assertEqual(self.event_ids(), ["e1", "e2", "e3", "e4"])

    def test_03_server_error_retries(self):
        api = MockSupplierAPI(self.pages, {START: [HttpError(503, 4)]})
        self.run_sync(api)
        self.assertEqual(self.waits, [4])
        self.assertEqual(api.calls.count(START), 2)

    def test_04_nonretryable_unauthorized_stops_immediately(self):
        api = MockSupplierAPI(self.pages, {START: [HttpError(401)]})
        with self.assertRaises(HttpError) as caught:
            self.run_sync(api)
        self.assertEqual(caught.exception.status, 401)
        self.assertEqual(api.calls, [START])
        self.assertEqual(self.waits, [])
        self.assertEqual(self.checkpoint(), (START, 0))
        self.assertEqual(self.event_ids(), [])

    def test_05_retry_exhaustion_preserves_checkpoint(self):
        api = MockSupplierAPI(self.pages, {"page-2": [TimeoutError() for _ in range(3)]})
        with self.assertRaises(RetryExhausted):
            self.run_sync(api)
        self.assertEqual(api.calls, [START, "page-2", "page-2", "page-2"])
        self.assertEqual(self.waits, [1, 2])
        self.assertEqual(self.checkpoint(), ("page-2", 0))
        self.assertEqual(self.event_ids(), ["e1", "e2"])

    def test_06_retry_after_beyond_budget_stops_no_early_retry(self):
        api = MockSupplierAPI(self.pages, {START: [HttpError(429, 120)]})
        with self.assertRaises(IntegrationError):
            self.run_sync(api)
        self.assertEqual(api.calls, [START])
        self.assertEqual(self.waits, [])
        self.assertEqual(self.checkpoint(), (START, 0))

    def test_07_invalid_retry_after_rejected(self):
        api = MockSupplierAPI(self.pages, {START: [HttpError(429, -3)]})
        with self.assertRaises(IntegrationError):
            self.run_sync(api)
        self.assertEqual(self.waits, [])
        self.assertEqual(self.checkpoint(), (START, 0))

    def test_08_completion_rerun_does_not_fetch_or_insert(self):
        api = MockSupplierAPI(self.pages)
        self.run_sync(api)
        calls_before = api.calls.copy()
        report = self.run_sync(api)
        self.assertEqual(report, {"inserted": 0, "duplicates": 0, "pages": 0, "finished": True})
        self.assertEqual(api.calls, calls_before)
        self.assertEqual(self.event_ids(), ["e1", "e2", "e3", "e4"])

    def test_09_persistent_restart_after_retry_exhaustion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "resume.sqlite")
            first_db = connect(path)
            try:
                api = MockSupplierAPI(self.pages, {"page-2": [TimeoutError() for _ in range(3)]})
                with self.assertRaises(RetryExhausted):
                    sync(first_db, api, sleep=self.waits.append)
            finally:
                first_db.close()
            restarted_db = connect(path)
            try:
                fresh_api = MockSupplierAPI(self.pages)
                report = sync(restarted_db, fresh_api, sleep=self.waits.append)
                self.assertEqual(fresh_api.calls, ["page-2", "page-3"])
                self.assertEqual(report, {"inserted": 2, "duplicates": 1, "pages": 2, "finished": True})
                self.assertEqual(restarted_db.execute("SELECT COUNT(*) FROM fulfillment_events").fetchone()[0], 4)
            finally:
                restarted_db.close()

    def test_10_fault_before_checkpoint_rolls_back_rows_and_cursor(self):
        def injected_failure():
            raise RuntimeError("synthetic fault after event inserts before checkpoint")
        with self.assertRaises(RuntimeError):
            self.run_sync(before_checkpoint=injected_failure)
        self.assertEqual(self.event_ids(), [])
        self.assertEqual(self.checkpoint(), (START, 0))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM consumed_cursors").fetchone()[0], 0)
        report = self.run_sync()
        self.assertEqual(report["inserted"], 4)

    def test_11_changed_payload_rolls_back_entire_page(self):
        self.pages["page-2"] = Page((Event("extra", "order-C", "packed"),
                                     Event("e2", "order-A", "delivered")), "page-3")
        with self.assertRaises(DataConflict):
            self.run_sync()
        self.assertEqual(self.event_ids(), ["e1", "e2"])
        self.assertEqual(self.checkpoint(), ("page-2", 0))
        self.assertEqual(self.db.execute("SELECT status FROM fulfillment_events WHERE event_id='e2'").fetchone(),
                         ("shipped",))

    def test_12_malformed_record_stops_before_page_write(self):
        self.pages["page-2"] = Page((Event("extra","order-C","packed"), Event("", "order-D", "shipped")), None)
        with self.assertRaises(IntegrationError):
            self.run_sync()
        self.assertEqual(self.event_ids(), ["e1", "e2"])
        self.assertEqual(self.checkpoint(), ("page-2", 0))

    def test_13_immediate_cursor_loop_detected(self):
        self.pages[START] = Page(self.pages[START].events, START)
        with self.assertRaises(CursorError):
            self.run_sync()
        self.assertEqual(self.event_ids(), [])
        self.assertEqual(self.checkpoint(), (START, 0))

    def test_14_backward_cursor_loop_detected(self):
        self.pages["page-3"] = Page(self.pages["page-3"].events, START)
        with self.assertRaises(CursorError):
            self.run_sync()
        self.assertEqual(self.event_ids(), ["e1", "e2", "e3"])
        self.assertEqual(self.checkpoint(), ("page-3", 0))

    def test_15_empty_intermediate_page_advances(self):
        self.pages["page-2"] = Page((), "page-3")
        report = self.run_sync()
        self.assertEqual(report, {"inserted": 3, "duplicates": 0, "pages": 3, "finished": True})
        self.assertEqual(self.event_ids(), ["e1", "e2", "e4"])

    def test_16_duplicate_inside_single_page_writes_once(self):
        event = Event("x", "order-X", "packed")
        self.pages = {START: Page((event, event), None)}
        report = self.run_sync()
        self.assertEqual(report, {"inserted": 1, "duplicates": 1, "pages": 1, "finished": True})
        self.assertEqual(self.event_ids(), ["x"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
