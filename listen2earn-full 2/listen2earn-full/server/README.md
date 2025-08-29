
# Listen2Earn — Server (FastAPI, JWT)

## Quick start
```bash
cd server
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn main:app --reload --port 8000
```
API docs: http://localhost:8000/docs

### Auth
- `POST /register` returns `{ token }` (device id + optional email/password)
- Include `Authorization: Bearer <token>` for protected endpoints

### Payouts
- `POST /cashout` queues a payout
- `POST /admin/payouts/process` (admin token required) simulates processing and marks as `sent`
