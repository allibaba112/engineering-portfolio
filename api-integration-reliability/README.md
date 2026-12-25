# API Integration Reliability | Supplier Event Sync

**Original, self-directed sandbox case study by OpenGuard Labs. Not client work.**
Python 3.12 and SQLite, standard library only. No networking, credentials,
production data, real customers, payments, or OpenGuard Pay code.

[26-second portfolio walkthrough (MP4)](walkthrough.mp4)

## Business problem

An online shop must import immutable fulfillment events from a supplier. Missing
events make order-tracking unreliable; duplicate events can cause duplicate
notifications downstream. A rate limit can interrupt an import halfway through.
The goal here is to store a complete, de-duplicated set of supplier events with
a restartable local checkpoint. This is a simulated event feed, not an existing
supplier integration.

## Evidence

| Fault in deliberately simplified baseline | Corrected behavior observed |
|---|---|
| First-page-only reader returned 2 of 4 unique events | Corrected reader visited all three pages and persisted 4 of 4 unique events |
| Raw append returned 5 rows for 4 event IDs | Corrected reader ignored the one exact duplicate and inserted four rows |
| HTTP 429 aborted raw append | Corrected reader recovered from one HTTP 429 and one timeout on the second page |
| No explicit retry/checkpoint protection | Retry exhaustion preserved the last committed cursor; restarting against the same SQLite file resumed at page two |
| Interrupted page writes could be incomplete without a transaction | Injected exception between writes and checkpoint update rolled back inserts, cursor history and checkpoint together |

The successful end-to-end fixture recorded five provider calls: START, page-2,
page-2, page-2, page-3. It recorded two simulated waits of two seconds each.
A second completed sync made no additional calls and inserted zero records.

**Executed results: 19/19 test cases passed** (3 baseline-fault reproduction
cases and 16 corrected-behavior cases). Counts are test cases, not distinct
clients, transactions or production runs. Results in `test-output.txt` and
`demo-output.json` are captured directly from actual executions.

## Technical approach

- Cursor pagination including empty intermediate pages.
- Bounded three-attempt retry for selected transient responses and timeouts.
  For 429/503, accepts nonnegative integer Retry-After within an eight-second
  wait budget; a larger or invalid value stops rather than retrying early.
- Immutable event-ID de-duplication with strict conflict detection: an identical
  record is ignored, but changed payload for that ID rejects the entire page.
- SQLite transaction commits event inserts, consumed cursor and next checkpoint
  together. A completed run is a no-op on rerun. Unresolved transient failure
  does not advance the cursor.
- Reject invalid records, nonretryable HTTP errors and immediate or backward
  cursor loops without committing the failed page.

## Reproduce locally

No dependencies, accounts, secrets or downloads required. From this directory:

```sh
python3 -m unittest -v test_sync_demo
python3 sync_demo.py
```

To illustrate persistent completion/checkpoint across process runs:

```sh
python3 sync_demo.py --db ./example.sqlite
python3 sync_demo.py --db ./example.sqlite
```

Use a new SQLite filename for a fresh successful demo. The files in this
package are source and captured results only; no database or customer records
are distributed.

## Scope and limitations

The API is an in-process scripted transport, not HTTP on a live network.
Transport failures, paging and wait schedules are deterministic simulations;
the example records delays rather than sleeping. SQLite transactions and the
on-disk restart test are real. The rollback test injects an exception, not OS
power loss. Records are immutable; this design does not synchronize mutable
supplier resources or continuous streaming cursors. It is intended for a
single-worker, finite page feed. It is not a production-scale benchmark and
does not prove real supplier API conformance, authentication, HTTP parsing,
concurrent workers, crash durability, or downstream notification behavior.

A client engagement could investigate one existing import or REST integration,
reproduce faults in a safe test environment, agree scope, repair the relevant
workflow, and hand over reproducible tests and a report. Actual provider
behavior, authentication, retry policies, and deployment would need separate
validation. No access to or changes to any live system without explicit
authorization.
