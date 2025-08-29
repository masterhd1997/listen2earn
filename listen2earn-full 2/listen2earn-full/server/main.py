
import os, json
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session
from dotenv import load_dotenv

from database import SessionLocal, init_db, User, ListenSession, EarnEvent, Payout
from auth import create_token, parse_token, hash_pw, check_pw
from payouts import process_queued_payouts

load_dotenv()

POINTS_PER_MINUTE = int(os.getenv("POINTS_PER_MINUTE", "1"))
POINTS_PER_USD = int(os.getenv("POINTS_PER_USD", "1000"))
DAILY_CAP_USD = float(os.getenv("DAILY_CAP_USD", "1.0"))
PAYOUT_THRESHOLD_USD = float(os.getenv("PAYOUT_THRESHOLD_USD", "5.0"))
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*")

app = FastAPI(title="Listen2Earn API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if CORS_ORIGINS == "*" else [CORS_ORIGINS],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def auth_user(authorization: str = Header(None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing token")
    token = authorization.split(" ", 1)[1]
    payload = parse_token(token)
    user = db.get(User, payload["sub"])
    if not user: raise HTTPException(401, "user not found")
    return user

class RegisterReq(BaseModel):
    device_id: str
    email: str | None = None
    password: str | None = None
    paypal_email: str | None = None

class LoginReq(BaseModel):
    email: str
    password: str

class TokenResp(BaseModel):
    token: str

class HeartbeatReq(BaseModel):
    station_id: str

class CheckinResp(BaseModel):
    ok: bool
    ts: str

class WalletResp(BaseModel):
    user_id: int
    points: int
    usd: float
    threshold_usd: float

class CashoutReq(BaseModel):
    pass

@app.on_event("startup")
def startup():
    init_db()

@app.get("/health")
def health():
    return {"ok": True, "ts": datetime.utcnow().isoformat()}

@app.post("/register", response_model=TokenResp)
def register(req: RegisterReq, db: Session = Depends(get_db)):
    user = db.query(User).filter((User.device_id == req.device_id) | (User.email == req.email)).first()
    if not user:
        user = User(device_id=req.device_id, email=req.email)
        if req.password: user.password_hash = hash_pw(req.password)
        if req.paypal_email: user.paypal_email = req.paypal_email
        db.add(user); db.commit(); db.refresh(user)
    else:
        if req.paypal_email: user.paypal_email = req.paypal_email
        db.commit()
    token = create_token(user.id, user.is_admin)
    return {"token": token}

@app.post("/login", response_model=TokenResp)
def login(req: LoginReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user or not user.password_hash or not check_pw(req.password, user.password_hash):
        raise HTTPException(401, "invalid credentials")
    token = create_token(user.id, user.is_admin)
    return {"token": token}

@app.get("/stations")
def stations():
    path = os.path.join(os.path.dirname(__file__), "..", "stations", "stations.json")
    with open(path, "r") as f:
        data = json.load(f)
    return {"stations": data}

def get_today_pts_usd(db: Session, user_id: int):
    day_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    events = db.query(EarnEvent).filter(EarnEvent.user_id == user_id, EarnEvent.created_at >= day_start).all()
    pts = sum(e.points for e in events)
    return pts, round(pts / POINTS_PER_USD, 4)

@app.post("/checkin", response_model=CheckinResp)
def checkin(user: User = Depends(auth_user), db: Session = Depends(get_db)):
    user.last_checkin_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "ts": user.last_checkin_at.isoformat()}

@app.post("/heartbeat")
def heartbeat(req: HeartbeatReq, user: User = Depends(auth_user), db: Session = Depends(get_db)):
    _, usd_today = get_today_pts_usd(db, user.id)
    if usd_today >= DAILY_CAP_USD:
        return {"awarded_points": 0, "reason": "daily_cap"}
    if not user.last_checkin_at or user.last_checkin_at < datetime.utcnow() - timedelta(minutes=45):
        return {"awarded_points": 0, "reason": "need_checkin"}
    pts = POINTS_PER_MINUTE
    db.add(EarnEvent(user_id=user.id, points=pts, reason="minute_listened", meta=req.station_id))
    sess = db.query(ListenSession).filter(ListenSession.user_id==user.id, ListenSession.station_id==req.station_id, ListenSession.ended_at.is_(None)).first()
    if not sess:
        sess = ListenSession(user_id=user.id, station_id=req.station_id)
        db.add(sess)
    sess.verified_seconds += 60
    db.commit()
    total_pts = sum(e.points for e in db.query(EarnEvent).filter(EarnEvent.user_id==user.id).all())
    return {"awarded_points": pts, "total_points": total_pts}

@app.get("/wallet", response_model=WalletResp)
def wallet(user: User = Depends(auth_user), db: Session = Depends(get_db)):
    total_pts = sum(e.points for e in db.query(EarnEvent).filter(EarnEvent.user_id==user.id).all())
    usd = round(total_pts / POINTS_PER_USD, 4)
    return {"user_id": user.id, "points": total_pts, "usd": usd, "threshold_usd": PAYOUT_THRESHOLD_USD}

@app.post("/cashout")
def cashout(user: User = Depends(auth_user), db: Session = Depends(get_db)):
    total_pts = sum(e.points for e in db.query(EarnEvent).filter(EarnEvent.user_id==user.id).all())
    usd = round(total_pts / POINTS_PER_USD, 2)
    if usd < PAYOUT_THRESHOLD_USD:
        raise HTTPException(400, f"min threshold ${PAYOUT_THRESHOLD_USD} not reached")
    p = Payout(user_id=user.id, points=total_pts, usd=usd, status="queued")
    db.add(p)
    db.add(EarnEvent(user_id=user.id, points=-total_pts, reason="cashout_queue"))
    db.commit()
    return {"status": "queued", "usd": usd, "payout_id": p.id}

@app.post("/admin/payouts/process")
def admin_process(authorization: str = Header(None), db: Session = Depends(get_db)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing token")
    payload = parse_token(authorization.split(" ",1)[1])
    if not payload.get("adm"): raise HTTPException(403, "admin only")
    process_queued_payouts(db)
    return {"ok": True}

@app.get("/earn-history")
def earn_history(user: User = Depends(auth_user), db: Session = Depends(get_db)):
    events = db.query(EarnEvent).filter(EarnEvent.user_id==user.id).order_by(EarnEvent.created_at.desc()).limit(200).all()
    return {"events":[{"points":e.points,"reason":e.reason,"meta":e.meta,"at": e.created_at.isoformat()} for e in events]}
