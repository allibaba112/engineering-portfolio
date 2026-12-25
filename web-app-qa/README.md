# Web Application QA | Tenant Access & Role Regression Testing

**Self-directed, AI-assisted engineering demonstration.** This is original synthetic proof of work, not a client engagement, live application, penetration test, production-readiness assessment, or certification. No OpenGuard Pay source or devnet data is included, and no external system was tested.

[26-second portfolio walkthrough (MP4)](walkthrough.mp4)

## Business problem

A shared help-desk SaaS should let each organization see its own tickets and permit agents, not read-only viewers, to write a note. A functional UI alone does not demonstrate that the backend enforces that boundary. This local two-tenant fixture demonstrates detection, repair and regression testing through real HTTP requests.

## Evidence

Executed with Python 3.12.16 using only standard-library modules. No external APIs, packages, accounts, or costs.

| Scenario | Deliberately faulty baseline (observed) | Corrected behavior (observed) |
| --- | --- | --- |
| Alpha agent reads Bravo ticket | HTTP 200; foreign subject returned | HTTP 404; matches nonexistent ticket response |
| Alpha agent adds note to Bravo ticket | HTTP 201; persisted in fixture state | HTTP 404; Bravo's notes remain unchanged |
| Read-only viewer adds note | HTTP 201; note added | HTTP 403; notes unchanged |
| Blank note posted | HTTP 201; blank note stored | HTTP 400; notes unchanged |

**Actual test run: 24/24 tests passed**, consisting of **4 baseline defect-reproduction tests** (success means the deliberately seeded fault was observed) and **20 corrected-behavior regression tests**. The corrected tests include own-tenant reads, reverse-tenant denial, authorized writes, immutable state after denied writes, invalid and missing fixture credentials, forged role/tenant header rejection, malformed JSON, unexpected attributes, non-object JSON, wrong content type, note-length limits and request-body size bounds. See `test-results.txt`.

## Implementation

- Derive tenant and role from the server's fixed synthetic identity fixture, never from request-supplied identity headers.
- Look up the ticket with an explicit tenant-bound access check before returning or mutating it.
- Return the same 404 response for unknown and foreign ticket IDs.
- Require an agent role for mutations; validate media type, JSON object shape, note length, and allowed fields.
- Check successful operations and confirm that denied operations leave fixture state unchanged.

## Reproducibility

Run from the directory containing these files:

```sh
python3 -m unittest -v test_app
```

Tests create a fresh local server on an ephemeral loopback port for each case, use the ordinary HTTP entrypoints, and shut down after each case. They run without internet access. Alternatively, start the corrected demonstration manually:

```sh
python3 app.py --mode corrected --port 8000
```

Then use the public synthetic credentials documented here. **No production credentials or data.**

```sh
curl -i -H 'Authorization: Bearer alpha-agent-demo' http://127.0.0.1:8000/tickets/A101
curl -i -H 'Authorization: Bearer alpha-agent-demo' http://127.0.0.1:8000/tickets/B201
curl -i -H 'Authorization: Bearer alpha-viewer-demo' -H 'Content-Type: application/json' -d '{"note":"example"}' http://127.0.0.1:8000/tickets/A101/notes
```

Only the local demonstration server is addressed. Stop it with Ctrl-C.

## Suitable client engagement

A scoped functional and regression review of one authorized SaaS workflow: agree on roles and access boundaries, reproduce observed issues in a sanctioned test environment, implement agreed fixes, run positive and negative regression tests and provide a reproducible evidence report. Larger application coverage, production identity systems and additional assurance require separate scope.

## Limits

All identities, tickets and notes are fictional. This demo uses a fixed in-memory token lookup instead of a production identity provider and retains no state across restarts. There is no database, cryptographic JWT validation, TLS, browser frontend, external customer environment or high-concurrency/load test. The 20 corrected checks establish only the behavior covered by the tests. No claim of full application security or compliance.
