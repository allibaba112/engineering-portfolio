"""Offline, deterministic fulfillment-event API integration reliability case study."""
from __future__ import annotations
import argparse
import json
import sqlite3
from dataclasses import dataclass
from typing import Callable

START = "START"
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 8


@dataclass(frozen=True)
class Event:
    event_id: str
    order_id: str
    status: str


@dataclass(frozen=True)
class Page:
    events: tuple[Event, ...]
    next_cursor: str | None


class HttpError(Exception):
    def __init__(self, status: int, retry_after: int | None = None):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retry_after = retry_after


class IntegrationError(Exception):
    pass


class RetryExhausted(IntegrationError):
    pass


class DataConflict(IntegrationError):
    pass


class CursorError(IntegrationError):
    pass


class MockSupplierAPI:
    """Scripted, in-process API transport. It does not use networking."""
    def __init__(self, pages: dict[str, Page], failures: dict[str, list[Exception]] | None = None):
        self.pages = pages
        self.failures = {cursor: list(items) for cursor, items in (failures or {}).items()}
        self.calls: list[str] = []

    def fetch(self, cursor: str) -> Page:
        self.calls.append(cursor)
        pending = self.failures.get(cursor, [])
        if pending:
            raise pending.pop(0)
        return self.pages[cursor]


def baseline_first_page_only(api: MockSupplierAPI) -> list[Event]:
    """Deliberate baseline defect: fails to follow next_cursor."""
    return list(api.fetch(START).events)


def baseline_append_pages(api: MockSupplierAPI) -> list[Event]:
    """Deliberate baseline defects: raw append, no retry or checkpoint."""
    cursor: str | None = START
    rows: list[Event] = []
    while cursor is not None:
        page = api.fetch(cursor)
        rows.extend(page.events)
        cursor = page.next_cursor
    return rows


def fetch_with_retries(api: MockSupplierAPI, cursor: str, sleep: Callable[[float], None]) -> Page:
    """Retry only transient errors with bounded waits and a strict attempt budget."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            return api.fetch(cursor)
        except HttpError as exc:
            if exc.status not in (429, 500, 502, 503, 504):
                raise
            delay = 2**attempt
            if exc.status in (429, 503) and exc.retry_after is not None:
                if type(exc.retry_after) is not int or exc.retry_after < 0:
                    raise IntegrationError("invalid numeric Retry-After") from exc
                if exc.retry_after > MAX_WAIT_SECONDS:
                    raise IntegrationError("Retry-After exceeds local wait budget; stop safely") from exc
                delay = max(delay, exc.retry_after)
            cause = exc
        except TimeoutError as exc:
            delay = 2**attempt
            cause = exc
        if attempt == MAX_ATTEMPTS - 1:
            raise RetryExhausted(f"retry limit reached for cursor {cursor}") from cause
        sleep(delay)
    raise AssertionError("unreachable")


def connect(path: str = ":memory:") -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    with db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS fulfillment_events (
            event_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, status TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS checkpoint (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1),
            cursor TEXT, finished INTEGER NOT NULL CHECK(finished IN (0,1)),
            CHECK((finished=1 AND cursor IS NULL) OR (finished=0 AND cursor IS NOT NULL))
        );
        CREATE TABLE IF NOT EXISTS consumed_cursors (cursor TEXT PRIMARY KEY);
        INSERT OR IGNORE INTO checkpoint VALUES(1, 'START', 0);
        """)
    return db


def validate_page(page: Page) -> None:
    if not isinstance(page, Page) or not isinstance(page.events, tuple):
        raise IntegrationError("invalid page schema")
    if page.next_cursor is not None and (not isinstance(page.next_cursor, str) or not page.next_cursor.strip()):
        raise CursorError("invalid next cursor")
    for event in page.events:
        if not isinstance(event, Event) or not all(
            isinstance(value, str) and value.strip()
            for value in (event.event_id, event.order_id, event.status)
        ):
            raise IntegrationError("invalid event schema")
        if event.status not in {"packed", "shipped", "delivered"}:
            raise IntegrationError("unknown fulfillment status")


def sync(db: sqlite3.Connection, api: MockSupplierAPI, *, sleep: Callable[[float], None],
         before_checkpoint: Callable[[], None] | None = None) -> dict[str, object]:
    """Single-worker sync for an immutable event feed.

    A page's inserts, consumed-cursor registration and checkpoint update commit
    together. Exact replay is harmless; changed content for the same ID stops.
    """
    inserted = duplicates = pages = 0
    while True:
        cursor, finished = db.execute("SELECT cursor, finished FROM checkpoint WHERE singleton=1").fetchone()
        if finished:
            return {"inserted": inserted, "duplicates": duplicates, "pages": pages, "finished": True}
        page = fetch_with_retries(api, cursor, sleep)
        validate_page(page)

        # Explicit write transaction keeps all page effects and progress together.
        db.execute("BEGIN IMMEDIATE")
        try:
            # Reject if another worker changed state after our read (demo is single-worker).
            current = db.execute("SELECT cursor, finished FROM checkpoint WHERE singleton=1").fetchone()
            if current != (cursor, 0):
                raise IntegrationError("checkpoint changed; restart this sync")
            if page.next_cursor is not None and (
                page.next_cursor == cursor or db.execute(
                    "SELECT 1 FROM consumed_cursors WHERE cursor=?", (page.next_cursor,)
                ).fetchone()
            ):
                raise CursorError("cursor loop: refusing to advance")

            page_inserted = page_duplicates = 0
            for event in page.events:
                payload = (event.order_id, event.status)
                known = db.execute("SELECT order_id,status FROM fulfillment_events WHERE event_id=?",
                                   (event.event_id,)).fetchone()
                if known is not None:
                    if known != payload:
                        raise DataConflict(f"changed payload for event {event.event_id}")
                    page_duplicates += 1
                else:
                    db.execute("INSERT INTO fulfillment_events VALUES (?,?,?)",
                               (event.event_id, *payload))
                    page_inserted += 1
            db.execute("INSERT INTO consumed_cursors VALUES (?)", (cursor,))
            if before_checkpoint is not None:
                before_checkpoint()
            db.execute("UPDATE checkpoint SET cursor=?, finished=? WHERE singleton=1",
                       (page.next_cursor, int(page.next_cursor is None)))
            db.commit()
        except BaseException:
            db.rollback()
            raise
        inserted += page_inserted
        duplicates += page_duplicates
        pages += 1


def demo_pages() -> dict[str, Page]:
    a = Event("e1", "order-A", "packed")
    b = Event("e2", "order-A", "shipped")
    c = Event("e3", "order-B", "packed")
    d = Event("e4", "order-A", "delivered")
    return {START: Page((a,b), "page-2"),
            "page-2": Page((b,c), "page-3"), "page-3": Page((d,), None)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=":memory:", help="optional SQLite path; existing DB resumes")
    args = parser.parse_args()
    pages = demo_pages()
    first = baseline_first_page_only(MockSupplierAPI(pages))
    unchecked = baseline_append_pages(MockSupplierAPI(pages))
    try:
        baseline_append_pages(MockSupplierAPI(pages, {"page-2": [HttpError(429, 2)]}))
    except HttpError as exc:
        failure = str(exc)
    else:
        failure = "not reproduced"

    api = MockSupplierAPI(pages, {"page-2": [HttpError(429, 2), TimeoutError("simulated timeout")]})
    sleeps: list[float] = []
    db = connect(args.db)
    try:
        report = sync(db, api, sleep=sleeps.append)
        print(json.dumps({
            "fixture": "synthetic immutable fulfillment-event feed",
            "baseline_first_page_rows": len(first),
            "baseline_full_raw_rows": len(unchecked),
            "baseline_unique_event_ids": len({item.event_id for item in unchecked}),
            "baseline_transient_failure": failure,
            "corrected": report,
            "persisted_unique_events": db.execute("SELECT COUNT(*) FROM fulfillment_events").fetchone()[0],
            "provider_calls": api.calls,
            "recorded_waits_seconds": sleeps,
            "second_run": sync(db, api, sleep=sleeps.append)
        }, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
