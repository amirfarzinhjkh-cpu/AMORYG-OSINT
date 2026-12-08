import os
import re
import json
import hmac
import sqlite3
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse
from contextlib import contextmanager

from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

APP_VERSION = "0.2.0"
DB_PATH = os.getenv("DATABASE_PATH", "amoryg_osint.db")
API_TOKEN = os.getenv("API_TOKEN", "")
if not API_TOKEN:
    raise RuntimeError("API_TOKEN is required. Set a long random secret before starting the API.")

app = FastAPI(
    title="AMORYG OSINT API",
    version=APP_VERSION,
    description="Evidence and case management for lawful public-source research. This API does not scrape Instagram."
)

origins = [x.strip() for x in os.getenv("CORS_ORIGINS", "").split(",") if x.strip()]
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

def now_iso():
    return datetime.now(timezone.utc).isoformat()

@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS cases (
            case_id TEXT PRIMARY KEY, subject TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS evidence (
            evidence_id TEXT PRIMARY KEY, case_id TEXT NOT NULL,
            claim_type TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL,
            source_url TEXT, observed_at TEXT NOT NULL, confidence INTEGER NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(case_id) REFERENCES cases(case_id) ON DELETE CASCADE
        )""")

init_db()

def require_token(authorization: str | None = Header(default=None)):
    expected = "Bearer " + API_TOKEN
    if not authorization or not hmac.compare_digest(authorization, expected):
        raise HTTPException(status_code=401, detail="Valid bearer token required")

def normalize_subject(value: str) -> str:
    raw = value.strip()
    if raw.startswith("@"):
        raw = raw[1:]
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urlparse(raw)
        if parsed.scheme != "https" or parsed.hostname not in {"instagram.com", "www.instagram.com"}:
            raise ValueError("Only https://instagram.com profile URLs are accepted.")
        raw = parsed.path.strip("/").split("/")[0] if parsed.path.strip("/") else ""
    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", raw):
        raise ValueError("Subject must be a public username (1-30 letters, digits, dots or underscores).")
    return raw

def validate_source(value):
    if value in (None, ""):
        return None
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Source URL must be an absolute HTTPS URL.")
    host = parsed.hostname.lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Private or local source hosts are not accepted.")
    return value

class CaseCreate(BaseModel):
    subject: str = Field(min_length=1, max_length=2048)
    @field_validator("subject")
    @classmethod
    def clean_subject(cls, value):
        try:
            return normalize_subject(value)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

class EvidenceCreate(BaseModel):
    claim_type: str = Field(description="fact, inference, or unknown")
    field: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=4000)
    source_url: str | None = Field(default=None, max_length=2048)
    observed_at: datetime | None = None
    confidence: int = Field(default=50, ge=0, le=100)
    notes: str = Field(default="", max_length=2000)

    @field_validator("claim_type")
    @classmethod
    def valid_claim_type(cls, value):
        if value not in {"fact", "inference", "unknown"}:
            raise ValueError("claim_type must be fact, inference, or unknown.")
        return value

    @field_validator("source_url")
    @classmethod
    def valid_source(cls, value):
        try:
            return validate_source(value)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("observed_at")
    @classmethod
    def aware_time(cls, value):
        if value and value.tzinfo is None:
            raise ValueError("observed_at must include a timezone.")
        return value

@app.get("/api/health")
def health():
    return {"status": "ok", "service": "AMORYG OSINT API", "version": APP_VERSION}

@app.post("/api/cases", dependencies=[Depends(require_token)])
def create_case(payload: CaseCreate):
    case_id = "AMY-" + uuid.uuid4().hex[:10].upper()
    stamp = now_iso()
    with db() as conn:
        conn.execute("INSERT INTO cases VALUES (?, ?, ?, ?)", (case_id, payload.subject, stamp, stamp))
    return {"case_id": case_id, "subject": payload.subject, "created_at": stamp, "evidence": []}

@app.get("/api/cases/{case_id}", dependencies=[Depends(require_token)])
def get_case(case_id: str):
    with db() as conn:
        case = conn.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(status_code=404, detail="Case not found")
        evidence = conn.execute("SELECT * FROM evidence WHERE case_id=? ORDER BY observed_at DESC", (case_id,)).fetchall()
    items = [dict(row) for row in evidence]
    facts = sum(x["claim_type"] == "fact" for x in items)
    return {**dict(case), "evidence": items, "metrics": {
        "sources": len({x["source_url"] for x in items if x["source_url"]}),
        "verified_observations": facts,
        "average_confidence": round(sum(x["confidence"] for x in items) / len(items)) if items else None
    }}

@app.post("/api/cases/{case_id}/evidence", dependencies=[Depends(require_token)])
def add_evidence(case_id: str, payload: EvidenceCreate):
    with db() as conn:
        exists = conn.execute("SELECT 1 FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Case not found")
        evidence_id = "EVD-" + uuid.uuid4().hex[:12].upper()
        observed = payload.observed_at.astimezone(timezone.utc).isoformat() if payload.observed_at else now_iso()
        conn.execute("""INSERT INTO evidence
            (evidence_id, case_id, claim_type, field, value, source_url, observed_at, confidence, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (evidence_id, case_id, payload.claim_type, payload.field, payload.value,
             payload.source_url, observed, payload.confidence, payload.notes))
        conn.execute("UPDATE cases SET updated_at=? WHERE case_id=?", (now_iso(), case_id))
    return {"evidence_id": evidence_id, "case_id": case_id, "observed_at": observed}

@app.delete("/api/cases/{case_id}", dependencies=[Depends(require_token)])
def delete_case(case_id: str):
    with db() as conn:
        cur = conn.execute("DELETE FROM cases WHERE case_id=?", (case_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Case not found")
        conn.execute("DELETE FROM evidence WHERE case_id=?", (case_id,))
    return {"deleted": True, "case_id": case_id}
