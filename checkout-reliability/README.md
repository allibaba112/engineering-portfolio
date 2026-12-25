# OpenGuard Labs | Checkout reliability case study

**Independent portfolio demonstration • synthetic payment events only • no real client or funds**

An application receives a payment provider's event but has to decide whether to grant access. A deliberately faulty baseline grants twice when events repeat, grants despite a wrong amount, and rolls back a paid status when an older failure arrives.

## Portfolio walkthrough & report

- [26-second walkthrough (MP4)](walkthrough.mp4)
- [Sample client delivery report (PDF)](sample-client-delivery-report.pdf) — example of how a scoped engineering engagement is documented, not a paid client deliverable.

## Run it

Python 3.12 tested; standard library only. Unzip this folder, then run:

```sh
python -m unittest -v
```

The three `ReproduceBaseline` tests assert the observed faulty behavior. They do not claim the baseline is correct. The sixteen `VerifyFix` tests exercise the corrected handler. The captured test-results.txt contains the actual local run.

## What changed

- Authenticate the synthetic event using HMAC over timestamp and raw payload; reject stale or malformed events.
- Compare integer minor-unit amount, currency, and order against the server's data.
- Detect conflicting event identifiers; distinguish event retries from a second event for the same payment.
- Serialize updates with SQLite BEGIN IMMEDIATE; retain one payment per paid order and one entitlement grant.
- Commit the order update and event record in the same transaction; a pre-commit fault rolls both back.
- Record failure evidence without revoking previously granted paid status.
- Test eight concurrent deliveries of a single event: one applied, seven duplicates.

## Limits

This is a controlled, local design demonstration using fictional order details and a deliberately public test secret. No Stripe, Paystack, Solana, real funds, customer system, network webhook endpoint, production processor, actual service delivery, regulatory or independent audit validation is involved. It does not prove general exactly-once message delivery, real financial finality, production readiness, refund/dispute handling, independent assurance or resilience across distributed hosts. For an actual engagement, we would inspect the client's provider semantics, operational constraints and authorization, then agree the test scope and acceptance criteria. No proprietary OpenGuard Pay code or internal data is included.

## Upwork portfolio description (draft)

**Checkout reliability engineering: duplicate events, wrong values and lost responses**

This self-directed engineering sample demonstrates how a checkout can appear to succeed while delivery and state recording are incorrect. We reproduced three failure modes in a deliberately faulty sandbox, implemented transactional event processing with signature and order validation, and verified 16 corrected behavior tests, including eight concurrent deliveries and a pre-commit rollback/retry. The project comes with reproducible Python tests and a concise findings report. It demonstrates a method for reviewing and repairing API and webhook workflows, not a completed client contract, security certification, or live payment integration.
