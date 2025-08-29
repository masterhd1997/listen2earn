
# Stub of PayPal payouts integration (to be wired with real credentials)
# For MVP we just simulate processing and mark as 'sent'.
from sqlalchemy.orm import Session
from database import Payout
from time import sleep

def process_queued_payouts(db: Session):
    payouts = db.query(Payout).filter(Payout.status=="queued").all()
    for p in payouts:
        p.status = "processing"
        db.commit(); db.refresh(p)
        sleep(0.1)
        p.status = "sent"
        p.processor_txn_id = f"SIM-{p.id:06d}"
        db.commit()
