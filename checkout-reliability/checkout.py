"""Synthetic checkout reliability demonstration. Not a PSP adapter."""
import hashlib
import hmac
import json
import sqlite3

SECRET = b"demo-only-not-a-production-key"
NOW = 1700000000

def sign(raw, timestamp=NOW):
    return hmac.new(SECRET, str(timestamp).encode()+b"."+raw, hashlib.sha256).hexdigest()

def event(event_id="evt-1", payment="pay-1", order="order-A",
          amount=1500, currency="USD", kind="payment.succeeded"):
    return json.dumps(dict(event_id=event_id,payment=payment,order=order,
        amount=amount,currency=currency,kind=kind),sort_keys=True,separators=(",",":")).encode()

def setup(path):
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE orders(id TEXT PRIMARY KEY, amount INTEGER NOT NULL,
            currency TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            grants INTEGER NOT NULL DEFAULT 0, payment TEXT UNIQUE);
        CREATE TABLE events(id TEXT PRIMARY KEY, digest TEXT NOT NULL,
            outcome TEXT NOT NULL);
        INSERT INTO orders(id,amount,currency) VALUES('order-A',1500,'USD'),('order-B',1500,'USD');
        """)

def snapshot(path, order="order-A"):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT status,grants,payment FROM orders WHERE id=?", (order,)).fetchone()

def receipts(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

def broken_handler(path, raw):
    """Deliberately flawed baseline: blindly trusts body and increments on every retry."""
    e=json.loads(raw)
    with sqlite3.connect(path) as db:
        if e["kind"]=="payment.succeeded":
            db.execute("UPDATE orders SET status='paid',grants=grants+1 WHERE id=?",(e["order"],))
        else:
            db.execute("UPDATE orders SET status='failed' WHERE id=?",(e["order"],))

def handle(path, raw, signature, timestamp=NOW, now=NOW, fault=False):
    """Synthetic signed event processor; no real funds or external services."""
    if type(timestamp) is not int or abs(now-timestamp)>300:
        return "reject:timestamp"
    if not isinstance(signature,str) or len(signature)!=64 or not signature.isascii() or not hmac.compare_digest(signature,sign(raw,timestamp)):
        return "reject:signature"
    try:
        e=json.loads(raw)
        if not isinstance(e,dict) or set(e)!={"event_id","payment","order","amount","currency","kind"}:
            return "reject:schema"
        if any(type(e[k]) is not str or not e[k] or len(e[k])>128 for k in ("event_id","payment","order","currency","kind")) or type(e["amount"]) is not int or e["amount"]<=0:
            return "reject:schema"
        if e["kind"] not in ("payment.succeeded","payment.failed"):
            return "reject:kind"
    except (ValueError,UnicodeError):
        return "reject:schema"
    digest=hashlib.sha256(raw).hexdigest()
    db=sqlite3.connect(path,timeout=10,isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        prior=db.execute("SELECT digest FROM events WHERE id=?",(e["event_id"],)).fetchone()
        if prior:
            db.rollback()
            return "duplicate:event" if prior[0]==digest else "reject:event-conflict"
        row=db.execute("SELECT amount,currency,status,payment FROM orders WHERE id=?",(e["order"],)).fetchone()
        if not row or row[:2]!=(e["amount"],e["currency"]):
            db.rollback()
            return "reject:order-or-value"
        if e["kind"]=="payment.failed":
            # Failure is evidence, not authority to revoke settled access.
            outcome="recorded:failure"
        else:
            owner=db.execute("SELECT id FROM orders WHERE payment=?",(e["payment"],)).fetchone()
            if owner and owner[0]!=e["order"]:
                db.rollback()
                return "reject:payment-conflict"
            if row[2]=="paid":
                if row[3]!=e["payment"]:
                    db.rollback()
                    return "reject:already-paid"
                outcome="duplicate:payment"
            else:
                db.execute("UPDATE orders SET status='paid',grants=1,payment=? WHERE id=?",
                           (e["payment"],e["order"]))
                outcome="applied"
        db.execute("INSERT INTO events VALUES(?,?,?)",(e["event_id"],digest,outcome))
        if fault:
            raise RuntimeError("simulated pre-commit failure")
        db.commit()
        return outcome
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
