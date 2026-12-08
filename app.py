import os
import re
import time
import threading
import json
import socket
import ipaddress
import urllib.robotparser

import httpx
import feedparser
from bs4 import BeautifulSoup
import hmac
import sqlite3
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse
from contextlib import contextmanager

from fastapi import FastAPI, Header, HTTPException, Depends, Request
from fastapi.responses import FileResponse
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

APP_VERSION = "0.5.0"
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = os.getenv("DATABASE_PATH", "amoryg_osint.db")
API_TOKEN = os.getenv("API_TOKEN", "")
PUBLIC_SOURCE_DOMAINS = {x.strip().lower() for x in os.getenv("PUBLIC_SOURCE_DOMAINS", "").split(",") if x.strip()}
USER_AGENT = "AMORYG-OSINT/0.3 (+public-source research; contact: project owner)"
MAX_FEED_BYTES = 2_000_000
GDELT_API = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_MIN_INTERVAL = 5.0
_gdelt_lock = threading.Lock()
_gdelt_last_request = 0.0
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


def ensure_public_host(host: str):
    try:
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise HTTPException(status_code=400, detail="Source host could not be resolved.")
    addresses = {record[4][0] for record in records}
    if not addresses:
        raise HTTPException(status_code=400, detail="Source host has no public address.")
    for raw_ip in addresses:
        ip = ipaddress.ip_address(raw_ip)
        if not ip.is_global:
            raise HTTPException(status_code=400, detail="Private, local, or reserved network targets are blocked.")
    return addresses

def fetch_public_url(url: str, allow_404: bool = False) -> tuple[int, str, str]:
    try:
        validate_source(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    parsed = urlparse(url)
    host = parsed.hostname.lower()
    if not any(host == domain or host.endswith("." + domain) for domain in PUBLIC_SOURCE_DOMAINS):
        raise HTTPException(status_code=403, detail="Source domain is not in PUBLIC_SOURCE_DOMAINS allowlist.")
    ensure_public_host(host)
    try:
        with httpx.Client(timeout=12.0, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as client:
            with client.stream("GET", url) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    raise HTTPException(status_code=400, detail="Redirects are disabled for source safety.")
                if response.status_code >= 400 and not (allow_404 and response.status_code == 404):
                    raise HTTPException(status_code=502, detail=f"Source returned HTTP {response.status_code}.")
                chunks = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > MAX_FEED_BYTES:
                        raise HTTPException(status_code=413, detail="Feed exceeds the 2 MB collection limit.")
                    chunks.append(chunk)
                return response.status_code, response.headers.get("content-type", ""), b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not retrieve the public source.") from exc

def check_robots(feed_url: str):
    parsed = urlparse(feed_url)
    robots_url = f"https://{parsed.hostname}/robots.txt"
    status, _, body = fetch_public_url(robots_url, allow_404=True)
    if status == 404:
        return
    parser = urllib.robotparser.RobotFileParser()
    parser.set_url(robots_url)
    parser.parse(body.splitlines())
    if not parser.can_fetch(USER_AGENT, feed_url):
        raise HTTPException(status_code=403, detail="The source robots.txt disallows automated access to this feed.")

def search_gdelt(query: str, max_records: int = 25):
    """Search GDELT's documented public DOC 2.0 API; no article pages are crawled."""
    global _gdelt_last_request
    ensure_public_host("api.gdeltproject.org")
    with _gdelt_lock:
        now = time.monotonic()
        wait = GDELT_MIN_INTERVAL - (now - _gdelt_last_request)
        if wait > 0:
            raise HTTPException(
                status_code=429,
                detail=f"GDELT rate guard: retry in about {int(wait) + 1} seconds."
            )
        _gdelt_last_request = now
    try:
        with httpx.Client(timeout=20.0, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as client:
            response = client.get(GDELT_API, params={
                "query": query,
                "mode": "ArtList",
                "format": "json",
                "maxrecords": max_records,
                "timespan": "3m",
                "sort": "DateDesc",
            })
        if response.status_code == 429:
            raise HTTPException(status_code=503, detail="GDELT is rate-limiting requests. Try again later.")
        if response.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"GDELT returned HTTP {response.status_code}.")
        if len(response.content) > MAX_FEED_BYTES:
            raise HTTPException(status_code=502, detail="GDELT response exceeded the size limit.")
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="GDELT returned a non-JSON response.") from exc
        return payload.get("articles", [])
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not reach the GDELT public search API.") from exc


class RSSCollect(BaseModel):
    feed_url: str = Field(min_length=12, max_length=2048)
    max_items: int = Field(default=10, ge=1, le=20)

    @field_validator("feed_url")
    @classmethod
    def valid_feed_url(cls, value):
        try:
            return validate_source(value)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

@app.post("/api/cases/{case_id}/collect/rss", dependencies=[Depends(require_token)])
def collect_rss(case_id: str, payload: RSSCollect):
    with db() as conn:
        exists = conn.execute("SELECT 1 FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Case not found")

    check_robots(payload.feed_url)
    _, content_type, body = fetch_public_url(payload.feed_url)
    parsed_feed = feedparser.parse(body)
    if not parsed_feed.entries:
        raise HTTPException(status_code=422, detail="No RSS or Atom entries were found at this URL.")

    added = []
    stamp = now_iso()
    for entry in parsed_feed.entries[:payload.max_items]:
        title = BeautifulSoup(str(entry.get("title", "")), "html.parser").get_text(" ", strip=True)[:500]
        summary = BeautifulSoup(str(entry.get("summary", "")), "html.parser").get_text(" ", strip=True)[:2500]
        link = str(entry.get("link", "")).strip()
        if not title or not link or urlparse(link).scheme != "https":
            continue
        value = title + (("\\n" + summary) if summary else "")
        with db() as conn:
            duplicate = conn.execute(
                "SELECT 1 FROM evidence WHERE case_id=? AND source_url=? AND field='rss_item'",
                (case_id, link)
            ).fetchone()
            if duplicate:
                continue
            evidence_id = "EVD-" + uuid.uuid4().hex[:12].upper()
            conn.execute("""INSERT INTO evidence
                (evidence_id, case_id, claim_type, field, value, source_url, observed_at, confidence, notes)
                VALUES (?, ?, 'fact', 'rss_item', ?, ?, ?, 65, ?)""",
                (evidence_id, case_id, value, link, stamp,
                 "Observed as an item in a public RSS/Atom feed. This verifies feed content, not the truth of the article's claims."))
        added.append({"evidence_id": evidence_id, "title": title, "source_url": link})

    with db() as conn:
        conn.execute("UPDATE cases SET updated_at=? WHERE case_id=?", (stamp, case_id))
    return {
        "case_id": case_id,
        "feed_url": payload.feed_url,
        "content_type": content_type,
        "items_seen": min(len(parsed_feed.entries), payload.max_items),
        "items_added": len(added),
        "items": added,
        "collected_at": stamp,
        "method": "RSS/Atom public feed; allowlisted domain; robots.txt respected; redirects disabled"
    }

@app.post("/api/cases/{case_id}/search/public", dependencies=[Depends(require_token)])
def search_public_sources(case_id: str, max_items: int = 25):
    if max_items < 1 or max_items > 50:
        raise HTTPException(status_code=422, detail="max_items must be between 1 and 50.")
    with db() as conn:
        case = conn.execute("SELECT subject FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(status_code=404, detail="Case not found")
    subject = case["subject"]
    if len(subject) < 3:
        raise HTTPException(status_code=422, detail="Username must contain at least 3 characters for public search.")
    query = f'"{subject}"'
    articles = search_gdelt(query, max_items)
    stamp = now_iso()
    added = []
    for article in articles[:max_items]:
        title = str(article.get("title") or "").strip()[:500]
        link = str(article.get("url") or "").strip()
        domain = str(article.get("domain") or "").strip()[:255]
        seen = str(article.get("seendate") or "").strip()[:40]
        if not title or not link or urlparse(link).scheme != "https":
            continue
        value = title + (f"\\nSource domain: {domain}" if domain else "") + (f"\\nIndexed: {seen}" if seen else "")
        with db() as conn:
            duplicate = conn.execute(
                "SELECT 1 FROM evidence WHERE case_id=? AND source_url=? AND field='public_news_mention'",
                (case_id, link)
            ).fetchone()
            if duplicate:
                continue
            evidence_id = "EVD-" + uuid.uuid4().hex[:12].upper()
            conn.execute("""INSERT INTO evidence
                (evidence_id, case_id, claim_type, field, value, source_url, observed_at, confidence, notes)
                VALUES (?, ?, 'fact', 'public_news_mention', ?, ?, ?, 35, ?)""",
                (evidence_id, case_id, value, link, stamp,
                 "Found by exact-phrase query in the GDELT public news index. This is a search hit only; it does not verify that the article concerns the account owner or that its claims are true."))
        added.append({
            "evidence_id": evidence_id,
            "title": title,
            "source_url": link,
            "source_domain": domain,
            "indexed_at": seen or None,
        })
    with db() as conn:
        conn.execute("UPDATE cases SET updated_at=? WHERE case_id=?", (stamp, case_id))
    return {
        "case_id": case_id,
        "query": query,
        "provider": "GDELT DOC 2.0",
        "window": "last 3 months",
        "items_seen": len(articles[:max_items]),
        "items_added": len(added),
        "items": added,
        "searched_at": stamp,
        "limitations": [
            "Searches public online news indexed by GDELT, not all websites or Instagram.",
            "A username match may refer to a different person or context.",
            "Review every source manually before treating a result as relevant."
        ],
        "attribution": "GDELT Project — https://www.gdeltproject.org/"
    }



@app.get("/", include_in_schema=False)
def frontend_home():
    return FileResponse(BASE_DIR / "index.html")

@app.get("/style.css", include_in_schema=False)
def frontend_css():
    return FileResponse(BASE_DIR / "style.css", media_type="text/css")

@app.get("/script.js", include_in_schema=False)
def frontend_js():
    return FileResponse(BASE_DIR / "script.js", media_type="application/javascript")

class QuickSearchRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    max_items: int = Field(default=25, ge=1, le=50)

    @field_validator("username")
    @classmethod
    def clean_username(cls, value):
        try:
            return normalize_subject(value)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

@app.post("/api/search/public")
def quick_public_search(payload: QuickSearchRequest):
    """Unauthenticated, stateless public-news search for the same-origin UI.

    This route exposes no API token and stores no case data. GDELT's shared
    process-wide cooldown limits request frequency. Results are unreviewed hits.
    """
    query = f'"{payload.username}"'
    articles = search_gdelt(query, payload.max_items)
    results = []
    seen_urls = set()
    for article in articles[:payload.max_items]:
        title = str(article.get("title") or "").strip()[:500]
        url = str(article.get("url") or "").strip()
        if not title or not url or urlparse(url).scheme != "https" or url in seen_urls:
            continue
        seen_urls.add(url)
        results.append({
            "title": title,
            "url": url,
            "domain": str(article.get("domain") or "")[:255],
            "indexed_at": str(article.get("seendate") or "")[:40] or None,
            "status": "unreviewed_match",
        })
    return {
        "username": payload.username,
        "provider": "GDELT DOC 2.0",
        "searched_at": now_iso(),
        "items_seen": len(articles[:payload.max_items]),
        "items_found": len(results),
        "results": results,
        "notice": "نتیجه فقط تطبیق عبارت در نمایه خبرهای عمومی است؛ هویت صاحب حساب یا ارتباط مطلب با او را اثبات نمی‌کند.",
        "coverage": "خبرهای عمومی نمایه‌شده در GDELT طی سه ماه اخیر؛ نه کل وب و نه محتوای اینستاگرام.",
        "attribution": "https://www.gdeltproject.org/"
    }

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
