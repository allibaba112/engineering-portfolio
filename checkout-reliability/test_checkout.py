import concurrent.futures
import tempfile
import unittest
from pathlib import Path
from checkout import *

class Base(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=Path(self.temp.name)/"demo.sqlite"
        setup(self.db)
    def tearDown(self):
        self.temp.cleanup()
    def call(self,raw=None,**kwargs):
        raw=event() if raw is None else raw
        sig=kwargs.pop("signature",sign(raw,kwargs.get("timestamp",NOW)))
        return handle(self.db,raw,sig,**kwargs)

class ReproduceBaseline(Base):
    def test_duplicate_grant(self):
        broken_handler(self.db,event())
        broken_handler(self.db,event())
        self.assertEqual(snapshot(self.db)[1],2)
    def test_wrong_value_granted(self):
        broken_handler(self.db,event(amount=1))
        self.assertEqual(snapshot(self.db)[0],"paid")
    def test_late_failure_reverses_paid_status(self):
        broken_handler(self.db,event())
        broken_handler(self.db,event(event_id="evt-2",kind="payment.failed"))
        self.assertEqual(snapshot(self.db)[0],"failed")

class VerifyFix(Base):
    def test_valid_payment(self):
        self.assertEqual(self.call(),"applied")
        self.assertEqual(snapshot(self.db),("paid",1,"pay-1"))
        self.assertEqual(receipts(self.db),1)
    def test_duplicate_delivery(self):
        self.call()
        self.assertEqual(self.call(),"duplicate:event")
        self.assertEqual(snapshot(self.db)[1],1)
        self.assertEqual(receipts(self.db),1)
    def test_same_payment_new_event(self):
        self.call()
        self.assertEqual(self.call(event(event_id="evt-2")),"duplicate:payment")
        self.assertEqual(snapshot(self.db)[1],1)
    def test_event_id_conflict(self):
        self.call()
        self.assertEqual(self.call(event(payment="other")),"reject:event-conflict")
        self.assertEqual(receipts(self.db),1)
    def test_wrong_amount(self):
        self.assertEqual(self.call(event(amount=1)),"reject:order-or-value")
        self.assertEqual(snapshot(self.db),("pending",0,None))
        self.assertEqual(receipts(self.db),0)
    def test_wrong_currency(self):
        self.assertEqual(self.call(event(currency="EUR")),"reject:order-or-value")
    def test_unknown_order(self):
        self.assertEqual(self.call(event(order="unknown")),"reject:order-or-value")
    def test_tampered_signature(self):
        self.assertEqual(self.call(event(amount=1),signature=sign(event())),"reject:signature")
        self.assertEqual(receipts(self.db),0)
    def test_stale_signature(self):
        self.assertEqual(self.call(timestamp=NOW-301),"reject:timestamp")
    def test_failure_after_payment(self):
        self.call()
        self.assertEqual(self.call(event(event_id="evt-2",kind="payment.failed")),"recorded:failure")
        self.assertEqual(snapshot(self.db),("paid",1,"pay-1"))
    def test_failure_before_payment(self):
        self.call(event(event_id="evt-fail",kind="payment.failed"))
        self.assertEqual(snapshot(self.db),("pending",0,None))
        self.assertEqual(self.call(),"applied")
    def test_payment_used_across_orders(self):
        self.call()
        self.assertEqual(self.call(event(event_id="evt-2",order="order-B")),"reject:payment-conflict")
        self.assertEqual(snapshot(self.db,"order-B"),("pending",0,None))
    def test_new_payment_after_paid(self):
        self.call()
        self.assertEqual(self.call(event(event_id="evt-2",payment="pay-2")),"reject:already-paid")
        self.assertEqual(snapshot(self.db),("paid",1,"pay-1"))
    def test_rollback_and_retry(self):
        with self.assertRaises(RuntimeError):
            self.call(fault=True)
        self.assertEqual(snapshot(self.db),("pending",0,None))
        self.assertEqual(receipts(self.db),0)
        self.assertEqual(self.call(),"applied")
    def test_concurrent_retry(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            result=list(pool.map(lambda _: self.call(),range(8)))
        self.assertEqual(result.count("applied"),1)
        self.assertEqual(result.count("duplicate:event"),7)
        self.assertEqual(snapshot(self.db)[1],1)
    def test_malformed_signed_payload(self):
        self.assertEqual(self.call(b'{}'),"reject:schema")
        self.assertEqual(receipts(self.db),0)
if __name__=="__main__":
    unittest.main(verbosity=2)
