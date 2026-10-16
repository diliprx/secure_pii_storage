# PiiVault Guard

A secure vault for personal identifiable information (PII) — Aadhaar, PAN, passport numbers, medical records and documents — with per-record encryption, crypto-shredding, and a full access audit trail.

## 🔗 Live Demo

| | URL |
|---|---|
| **Web app** | **https://piivault-guard.netlify.app** |
| API (health check) | https://piivault-backend-pwgq.onrender.com/health |

> The API runs on Render's free tier and sleeps after 15 minutes of inactivity — the **first request can take ~50 seconds** while it wakes up. Register a new account on the login page to try it.

## Features

- **Envelope encryption** — every record and file gets its own AES-256-GCM data key; data keys are wrapped by a master key and stored in a **separate database** from the ciphertext.
- **Crypto-shredding** — deleting a record, file, or entire account destroys its keys, making the data permanently unrecoverable. Records can also be given an expiry date, after which their key is destroyed.
- **Ephemeral reveal** — decrypted values are shown for 5 seconds and never cached in the browser; every access is written to the audit log.
- **Hardened authentication** — single-use image CAPTCHA, bcrypt password hashing, JWT sessions, 15-minute lockout after 5 failed logins, and per-route rate limiting.
- **Role-based access** — User, Auditor (read-only audit logs and statistics) and Admin (user management, deletion-request approval).
- **Privacy controls** — encrypted backup export and a GDPR-style "right to erasure" request flow with admin approval.
- **Secure delivery** — strict Content-Security-Policy, HSTS, `nosniff`, clickjacking protection, TLS to the database.

## Architecture

```
React (Netlify)  ──HTTPS──▶  FastAPI (Render)  ──TLS──▶  TiDB Cloud (MySQL-compatible)
                                   │                       ├─ pii_db          (users, encrypted records/files, audit logs)
                                   │                       └─ key_storage_db  (wrapped per-record data keys)
                                   └─ master key held only in the server environment
```

## Tech Stack

- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, shadcn/ui
- **Backend:** FastAPI, SQLAlchemy, PyMySQL, `cryptography` (AES-GCM), passlib/bcrypt, python-jose, SlowAPI
- **Database:** MySQL 8 / TiDB Cloud Serverless
- **Hosting:** Netlify (frontend), Render (backend), TiDB Cloud (database) — all free tiers

## Running Locally

**Backend** (Python 3.11, MySQL 8 running locally):
```bash
cd backend
pip install -r requirements.txt
cp env.example .env          # fill in your MySQL password and generate SECRET_KEY
python init_db.py            # creates both databases, tables and seed accounts
python main.py               # API on http://127.0.0.1:8000  (docs at /docs)
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev                  # http://localhost:5173
```

Upgrading an existing database from an older version? Run `python backend/migrate_security_fixes.py` once.

## Deployment

- **Backend:** `render.yaml` is a Render Blueprint (New → Blueprint). Production requires `MASTER_ENCRYPTION_KEY` (64 hex chars) and a strong `SECRET_KEY`; set `MYSQL_SSL=true` for hosted MySQL.
- **Frontend:** `frontend/netlify.toml` (or `frontend/vercel.json`); set `VITE_API_URL` to the backend URL.

> ⚠️ Back up `MASTER_ENCRYPTION_KEY`. If it is lost or changed, all stored data becomes permanently unreadable.
