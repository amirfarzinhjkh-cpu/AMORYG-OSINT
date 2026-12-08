import os
import re
import time
import asyncio
import logging
from functools import lru_cache
import threading
import json
import socket
import ipaddress
import urllib.robotparser
from importlib import resources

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
from fastapi.responses import FileResponse, StreamingResponse
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

APP_VERSION = "0.9.1"
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = os.getenv("DATABASE_PATH", "amoryg_osint.db")
API_TOKEN = os.getenv("API_TOKEN", "")
PUBLIC_SOURCE_DOMAINS = {x.strip().lower() for x in os.getenv("PUBLIC_SOURCE_DOMAINS", "").split(",") if x.strip()}
USER_AGENT = "AMORYG-OSINT/0.8 (+public-source research)"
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
    description="Evidence and case management for lawful public-source research. No private Instagram content is accessed and no login or access-control bypass is performed."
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

_quick_search_hits = {}
_quick_search_lock = threading.Lock()
QUICK_SEARCH_WINDOW = 60
QUICK_SEARCH_LIMIT = 10

def enforce_quick_search_limit(client_key: str):
    now = time.monotonic()
    with _quick_search_lock:
        recent = [stamp for stamp in _quick_search_hits.get(client_key, []) if now - stamp < QUICK_SEARCH_WINDOW]
        if len(recent) >= QUICK_SEARCH_LIMIT:
            raise HTTPException(status_code=429, detail="Search limit reached. Try again in about one minute.")
        recent.append(now)
        _quick_search_hits[client_key] = recent
        if len(_quick_search_hits) > 2000:
            for key in list(_quick_search_hits)[:1000]:
                if key != client_key:
                    _quick_search_hits.pop(key, None)

def _public_json_get(host: str, url: str, params: dict):
    ensure_public_host(host)
    with httpx.Client(timeout=12.0, follow_redirects=False, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }) as client:
        response = client.get(url, params=params)
    if response.status_code >= 400:
        raise RuntimeError(f"{host} returned HTTP {response.status_code}")
    if len(response.content) > MAX_FEED_BYTES:
        raise RuntimeError(f"{host} response exceeded size limit")
    return response.json()


def search_wikipedia(username: str, limit: int):
    payload = _public_json_get("en.wikipedia.org", "https://en.wikipedia.org/w/api.php", {
        "action": "query", "list": "search", "srsearch": f'"{username}"',
        "format": "json", "utf8": 1, "srlimit": min(limit, 10),
    })
    items = []
    for row in payload.get("query", {}).get("search", []):
        page_id = row.get("pageid")
        title = BeautifulSoup(str(row.get("title", "")), "html.parser").get_text(" ", strip=True)
        if page_id and title:
            items.append({
                "title": title,
                "url": f"https://en.wikipedia.org/?curid={int(page_id)}",
                "domain": "en.wikipedia.org",
                "indexed_at": None,
                "provider": "Wikipedia",
                "snippet": BeautifulSoup(str(row.get("snippet", "")), "html.parser").get_text(" ", strip=True)[:500],
            })
    return items


def search_wikidata(username: str, limit: int):
    payload = _public_json_get("www.wikidata.org", "https://www.wikidata.org/w/api.php", {
        "action": "wbsearchentities", "search": username, "language": "en",
        "format": "json", "limit": min(limit, 10),
    })
    items = []
    for row in payload.get("search", []):
        entity_id = str(row.get("id", ""))
        if not re.fullmatch(r"Q[0-9]+", entity_id):
            continue
        items.append({
            "title": str(row.get("label") or entity_id)[:500],
            "url": f"https://www.wikidata.org/wiki/{entity_id}",
            "domain": "wikidata.org",
            "indexed_at": None,
            "provider": "Wikidata",
            "snippet": str(row.get("description") or "")[:500],
        })
    return items


def search_github_users(username: str, limit: int):
    payload = _public_json_get("api.github.com", "https://api.github.com/search/users", {
        "q": f"{username} in:login", "per_page": min(limit, 10),
    })
    items = []
    for row in payload.get("items", []):
        login = str(row.get("login") or "")
        profile_url = str(row.get("html_url") or "")
        if login and urlparse(profile_url).scheme == "https" and urlparse(profile_url).hostname == "github.com":
            items.append({
                "title": f"GitHub profile: {login}",
                "url": profile_url,
                "domain": "github.com",
                "indexed_at": None,
                "provider": "GitHub",
                "snippet": "Public GitHub account search result; handle similarity does not establish common identity.",
            })
    return items



def search_bing_instagram_profiles(username: str, limit: int):
    """Find Instagram profile URLs indexed by Bing RSS; never fetch Instagram pages."""
    host = "www.bing.com"
    ensure_public_host(host)
    try:
        with httpx.Client(timeout=15.0, follow_redirects=False, headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml",
        }) as client:
            response = client.get(
                "https://www.bing.com/search",
                params={"format": "rss", "q": f'site:instagram.com/{username} "{username}"'},
            )
        if response.status_code >= 400:
            raise RuntimeError(f"Bing returned HTTP {response.status_code}")
        if len(response.content) > MAX_FEED_BYTES:
            raise RuntimeError("Bing RSS response exceeded size limit")
        feed = feedparser.parse(response.content)
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError(f"Bing public search unavailable: {str(exc)[:160]}") from exc

    items, seen = [], set()
    reserved = {"p", "reel", "reels", "stories", "explore", "accounts", "about", "direct"}
    for entry in feed.entries[:max(1, min(limit * 3, 30))]:
        raw_url = str(entry.get("link") or "").strip()
        parsed = urlparse(raw_url)
        if parsed.scheme != "https" or parsed.hostname not in {"instagram.com", "www.instagram.com"}:
            continue
        parts = [part for part in parsed.path.split("/") if part]
        if not parts or parts[0].lower() in reserved or parts[0].lower() != username.lower():
            continue
        profile_url = f"https://www.instagram.com/{parts[0]}/"
        if profile_url.lower() in seen:
            continue
        seen.add(profile_url.lower())
        title = BeautifulSoup(str(entry.get("title") or ""), "html.parser").get_text(" ", strip=True)[:300]
        snippet = BeautifulSoup(str(entry.get("description") or ""), "html.parser").get_text(" ", strip=True)[:500]
        items.append({
            "title": title or f"Instagram profile candidate: @{parts[0]}",
            "url": profile_url,
            "domain": "instagram.com",
            "indexed_at": None,
            "provider": "Bing Web Search",
            "snippet": snippet or "این لینک در نمایه عمومی موتور جست‌وجو پیدا شده؛ وجود فعلی حساب و وضعیت خصوصی/عمومی آن مستقلاً تأیید نشده است.",
            "result_type": "instagram_profile_candidate",
            "profile_status": "unknown",
        })
        if len(items) >= limit:
            break
    return items


def search_bing_web_mentions(username: str, limit: int):
    """Broad public web index search; returns leads, not identity matches."""
    ensure_public_host("www.bing.com")
    with httpx.Client(timeout=15.0, follow_redirects=False, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/xml, text/xml",
    }) as client:
        response = client.get("https://www.bing.com/search", params={
            "format": "rss", "q": f'"{username}"',
        })
    if response.status_code >= 400:
        raise RuntimeError(f"Bing web search returned HTTP {response.status_code}")
    if len(response.content) > MAX_FEED_BYTES:
        raise RuntimeError("Bing web search response exceeded size limit")
    feed = feedparser.parse(response.content)
    items, seen = [], set()
    needle = username.casefold()
    for entry in feed.entries[:min(limit * 4, 60)]:
        url = str(entry.get("link") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            continue
        title = BeautifulSoup(str(entry.get("title") or ""), "html.parser").get_text(" ", strip=True)[:300]
        snippet = BeautifulSoup(str(entry.get("description") or ""), "html.parser").get_text(" ", strip=True)[:500]
        # Bing can return unrelated pages despite exact-phrase queries; require the exact handle.
        if needle not in " ".join((url, title, snippet)).casefold():
            continue
        key = url.split("#", 1)[0].lower()
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "title": title or f"Public web mention: {username}",
            "url": url,
            "domain": parsed.hostname,
            "indexed_at": None,
            "provider": "Bing Web Search",
            "snippet": snippet,
        })
        if len(items) >= limit:
            break
    return items


def search_gitlab_users(username: str, limit: int):
    payload = _public_json_get("gitlab.com", "https://gitlab.com/api/v4/users", {
        "username": username, "per_page": min(limit, 10),
    })
    items = []
    for row in payload if isinstance(payload, list) else []:
        login = str(row.get("username") or "")
        url = str(row.get("web_url") or "")
        parsed = urlparse(url)
        if login.lower() == username.lower() and parsed.scheme == "https" and parsed.hostname == "gitlab.com":
            items.append({
                "title": f"GitLab profile: {login}", "url": url, "domain": "gitlab.com",
                "indexed_at": None, "provider": "GitLab",
                "snippet": "Exact username returned by GitLab's public users API; identity linkage is unverified.",
            })
    return items


def search_stackoverflow_users(username: str, limit: int):
    payload = _public_json_get("api.stackexchange.com", "https://api.stackexchange.com/2.3/users", {
        "inname": username, "site": "stackoverflow", "pagesize": min(limit, 10),
        "order": "desc", "sort": "reputation",
    })
    items = []
    for row in payload.get("items", []):
        display = str(row.get("display_name") or "")
        url = str(row.get("link") or "")
        parsed = urlparse(url)
        if display and parsed.scheme == "https" and parsed.hostname == "stackoverflow.com":
            items.append({
                "title": f"Stack Overflow profile: {display}", "url": url,
                "domain": "stackoverflow.com", "indexed_at": None,
                "provider": "Stack Exchange API",
                "snippet": "Public Stack Overflow profile search result; display-name similarity is not identity proof.",
            })
    return items


def search_bluesky_actors(username: str, limit: int):
    payload = _public_json_get("public.api.bsky.app",
        "https://public.api.bsky.app/xrpc/app.bsky.actor.searchActors", {
            "q": username, "limit": min(limit, 10),
        })
    items = []
    for row in payload.get("actors", []):
        handle = str(row.get("handle") or "")
        did = str(row.get("did") or "")
        if handle and re.fullmatch(r"[a-zA-Z0-9.-]+", handle):
            items.append({
                "title": f"Bluesky profile: @{handle}",
                "url": f"https://bsky.app/profile/{handle}",
                "domain": "bsky.app", "indexed_at": None,
                "provider": "Bluesky public API",
                "snippet": str(row.get("description") or "Public actor search result; identity linkage is unverified.")[:500],
            })
    return items


def search_reddit_profile(username: str, limit: int):
    ensure_public_host("www.reddit.com")
    with httpx.Client(timeout=12.0, follow_redirects=False, headers={
        "User-Agent": "AMORYG-OSINT/0.8 (public profile lookup)",
        "Accept": "application/json",
    }) as client:
        response = client.get(f"https://www.reddit.com/user/{username}/about.json")
    if response.status_code == 404:
        return []
    if response.status_code in {403, 429}:
        raise RuntimeError(f"Reddit public endpoint returned HTTP {response.status_code}")
    if response.status_code >= 400:
        raise RuntimeError(f"Reddit returned HTTP {response.status_code}")
    if len(response.content) > MAX_FEED_BYTES:
        raise RuntimeError("Reddit response exceeded size limit")
    payload = response.json().get("data", {})
    actual = str(payload.get("name") or "")
    if actual.lower() != username.lower():
        return []
    return [{
        "title": f"Reddit profile: u/{actual}",
        "url": f"https://www.reddit.com/user/{actual}/",
        "domain": "reddit.com", "indexed_at": None,
        "provider": "Reddit public profile endpoint",
        "snippet": "Public profile endpoint returned a matching username; no private messages or restricted content are accessed.",
    }]


@lru_cache(maxsize=1)
def _load_sherlock_sites():
    from sherlock_project.sites import SitesInformation
    sites = SitesInformation()
    sites.remove_nsfw_sites()
    return sites


def search_hikerapi_profile(username: str, limit: int):
    """Fetch one Instagram profile record via HikerAPI; never request private media."""
    token = os.getenv("HIKERAPI_TOKEN", "").strip()
    if not token:
        raise RuntimeError("HIKERAPI_TOKEN is not configured on the server")
    url = "https://api.hikerapi.com/v1/user/by/username"
    try:
        with httpx.Client(timeout=18.0, follow_redirects=False, headers={
            "x-access-key": token,
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }) as client:
            response = client.get(url, params={"username": username})
        if response.status_code == 401 or response.status_code == 403:
            raise RuntimeError("HikerAPI rejected the API key or account permissions")
        if response.status_code == 402:
            raise RuntimeError("HikerAPI payment required (HTTP 402). Check account balance or plan in the HikerAPI dashboard; this is not evidence that the API key is invalid.")
        if response.status_code == 404:
            return []
        if response.status_code == 429:
            raise RuntimeError("HikerAPI rate limit reached")
        if response.status_code >= 400:
            raise RuntimeError(f"HikerAPI returned HTTP {response.status_code}")
        if len(response.content) > MAX_FEED_BYTES:
            raise RuntimeError("HikerAPI response exceeded size limit")
        profile = response.json()
    except httpx.HTTPError as exc:
        raise RuntimeError(f"HikerAPI request failed: {str(exc)[:160]}") from exc
    if not isinstance(profile, dict) or not profile.get("username"):
        raise RuntimeError("HikerAPI returned an unexpected profile response")

    handle = str(profile.get("username") or username).strip()
    is_private = bool(profile.get("is_private", False))
    is_verified = bool(profile.get("is_verified", False))
    details = [
        f"Username: @{handle}",
        f"Account type: {'private' if is_private else 'public'}",
        f"Verified: {'yes' if is_verified else 'no'}",
    ]
    for field, label in (
        ("full_name", "Display name"),
        ("follower_count", "Followers"),
        ("following_count", "Following"),
        ("media_count", "Posts"),
    ):
        value = profile.get(field)
        if value not in (None, ""):
            details.append(f"{label}: {str(value)[:120]}")
    biography = str(profile.get("biography") or "").strip()
    if biography:
        details.append("Bio: " + biography[:500])
    external_url = str(profile.get("external_url") or "").strip()
    if external_url.startswith("https://"):
        details.append("Public bio link: " + external_url[:500])

    return [{
        "title": f"Instagram profile: @{handle}",
        "url": f"https://www.instagram.com/{handle}/",
        "domain": "instagram.com",
        "indexed_at": None,
        "provider": "HikerAPI",
        "snippet": " | ".join(details) + (
            " | Private account: no posts, stories, followers list, or private content were requested."
            if is_private else " | Profile metadata returned by HikerAPI; verify manually."
        ),
        "result_type": "instagram_profile",
        "profile_status": "private" if is_private else "public",
        "is_verified": is_verified,
        "follower_count": profile.get("follower_count"),
        "following_count": profile.get("following_count"),
        "media_count": profile.get("media_count"),
    }]


def search_sherlock_accounts(username: str, limit: int):
    """Use Sherlock's maintained public-site definitions; no proxies or bypass modes."""
    from sherlock_project.sherlock import sherlock
    from sherlock_project.notify import QueryNotify
    all_sites = _load_sherlock_sites().sites
    preferred = (
        "instagram", "tiktok", "reddit", "pinterest", "tumblr", "soundcloud",
        "medium", "github", "gitlab", "twitch", "youtube", "steam",
        "deviantart", "behance", "dribbble", "flickr", "mastodon", "bluesky",
        "threads", "vk", "telegram", "snapchat", "keybase", "about.me",
    )
    selected = {}
    for key, site in all_sites.items():
        low = key.lower()
        if any(term in low for term in preferred):
            selected[key] = site.information
    selected = dict(list(selected.items())[:min(limit, 24)])
    if not selected:
        raise RuntimeError("Sherlock site manifest did not contain the curated site set")
    class QuietNotify(QueryNotify):
        def start(self, message=None):
            return None
        def update(self, result):
            return None
        def finish(self, message=None):
            return None
    results = sherlock(username, selected, QuietNotify(), timeout=7)
    items = []
    for site_name, row in results.items():
        status = row.get("status")
        if getattr(status, "value", str(status)).lower() != "claimed":
            continue
        url = str(row.get("url_user") or "")
        parsed = urlparse(url)
        if parsed.scheme == "https" and parsed.hostname:
            items.append({
                "title": f"{site_name} profile: @{username}",
                "url": url, "domain": parsed.hostname,
                "indexed_at": None, "provider": "Sherlock",
                "snippet": "Sherlock public-site username check reported a possible match. Verify manually; false positives and site blocks are possible.",
            })
    return items


async def search_maigret_accounts(username: str, limit: int):
    """Maigret check with conservative limits and profile parsing disabled."""
    from maigret import search as maigret_search
    from maigret.sites import MaigretDatabase
    # Resolve the dataset from the installed package, not the process working directory.
    dataset = resources.files("maigret").joinpath("resources", "data.json")
    if not dataset.is_file():
        raise RuntimeError("Maigret package data file resources/data.json is missing from the installed distribution")
    database = MaigretDatabase().load_from_path(str(dataset))
    sites = database.ranked_sites_dict(
        top=min(80, max(30, limit * 3)),
        excluded_tags=["nsfw", "dating"],
    )
    found = await maigret_search(
        username=username,
        site_dict=sites,
        logger=logging.getLogger("maigret"),
        timeout=7,
        is_parsing_enabled=False,
        max_connections=8,
        retries=0,
        no_progressbar=True,
    )
    items = []
    for site_name, row in found.items():
        status = row.get("status")
        try:
            is_found = status.is_found()
        except Exception:
            is_found = False
        url = str(row.get("url_user") or "")
        parsed = urlparse(url)
        if is_found and parsed.scheme == "https" and parsed.hostname:
            items.append({
                "title": f"{site_name} profile: @{username}",
                "url": url, "domain": parsed.hostname,
                "indexed_at": None, "provider": "Maigret",
                "snippet": "Maigret public-site username check reported a possible match. Profile parsing is disabled; verify manually.",
            })
    return items


async def _execute_search_provider(name, runner, timeout=35):
    try:
        if asyncio.iscoroutinefunction(runner):
            rows = await asyncio.wait_for(runner(), timeout=timeout)
        else:
            result = await asyncio.wait_for(asyncio.to_thread(runner), timeout=timeout)
            rows = await asyncio.wait_for(result, timeout=timeout) if asyncio.iscoroutine(result) else result
        return name, rows, None
    except Exception as exc:
        return name, [], str(exc)[:220]


def _sse(event_name: str, payload: dict):
    return "event: " + event_name + "\ndata: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


@app.post("/api/search/progress")
async def quick_public_search_progress(payload: QuickSearchRequest, request: Request):
    """Stream real provider completion events; progress counts completed providers."""
    client_key = request.client.host if request.client else "unknown"
    enforce_quick_search_limit(client_key)

    async def event_stream():
        providers = [
            ("Instagram profile index · Bing", lambda: search_bing_instagram_profiles(payload.username, payload.max_items)),
            ("Instagram profile · HikerAPI", lambda: search_hikerapi_profile(payload.username, payload.max_items)),
            ("Bing general web", lambda: search_bing_web_mentions(payload.username, payload.max_items)),
            ("GDELT news", lambda: [{
                "title": str(a.get("title") or "")[:500], "url": str(a.get("url") or ""),
                "domain": str(a.get("domain") or "")[:255],
                "indexed_at": str(a.get("seendate") or "")[:40] or None,
                "provider": "GDELT", "snippet": "",
            } for a in search_gdelt(f'"{payload.username}"', payload.max_items)]),
            ("Wikipedia", lambda: search_wikipedia(payload.username, payload.max_items)),
            ("Wikidata", lambda: search_wikidata(payload.username, payload.max_items)),
            ("GitHub", lambda: search_github_users(payload.username, payload.max_items)),
            ("GitLab", lambda: search_gitlab_users(payload.username, payload.max_items)),
            ("Stack Overflow", lambda: search_stackoverflow_users(payload.username, payload.max_items)),
            ("Bluesky", lambda: search_bluesky_actors(payload.username, payload.max_items)),
            ("Reddit", lambda: search_reddit_profile(payload.username, payload.max_items)),
            ("Sherlock · GitHub project", lambda: search_sherlock_accounts(payload.username, 24)),
            ("Maigret · GitHub project", lambda: search_maigret_accounts(payload.username, payload.max_items)),
        ]
        total = len(providers)
        completed = 0
        all_results, all_statuses, seen = [], [], set()
        yield _sse("progress", {
            "username": payload.username, "completed": 0, "total": total,
            "percent": 0, "providers": [], "results": [],
            "message": "جست‌وجو در منابع عمومی آغاز شد",
        })
        tasks = [
            asyncio.create_task(_execute_search_provider(name, runner, 45 if "Maigret" in name else 30))
            for name, runner in providers
        ]
        for task in asyncio.as_completed(tasks):
            name, rows, error = await task
            completed += 1
            added = 0
            if not error:
                for row in rows[:payload.max_items]:
                    url = str(row.get("url") or "").strip()
                    title = str(row.get("title") or "").strip()
                    parsed = urlparse(url)
                    if not title or parsed.scheme != "https" or not parsed.hostname:
                        continue
                    key = url.lower().split("#", 1)[0]
                    if key in seen:
                        continue
                    seen.add(key)
                    all_results.append({**row, "status": "unreviewed_match"})
                    added += 1
            status = {
                "provider": name, "status": "unavailable" if error else "ok",
                "items": added,
            }
            if error:
                status["reason"] = error
            all_statuses.append(status)
            yield _sse("progress", {
                "username": payload.username, "completed": completed, "total": total,
                "percent": round(completed * 100 / total), "providers": all_statuses,
                "results": all_results, "last_provider": name,
                "message": f"{name}: {'ناموفق/در دسترس نیست' if error else str(added) + ' نتیجه جدید'}",
            })
        yield _sse("complete", {
            "username": payload.username, "searched_at": now_iso(),
            "provider_count": len(all_statuses),
            "successful_provider_count": sum(p["status"] == "ok" for p in all_statuses),
            "failed_provider_count": sum(p["status"] != "ok" for p in all_statuses),
            "providers": all_statuses, "items_found": len(all_results),
            "results": all_results,
            "notice": "نتایج تطبیق عمومی هستند؛ هویت یا ارتباط حساب‌ها با یک شخص اثبات نمی‌شود.",
            "coverage": "Bing, GDELT, Wikipedia, Wikidata, GitHub, GitLab, Stack Overflow, Bluesky, Reddit, Sherlock and Maigret. Private content is not accessed.",
        })

    return StreamingResponse(
        event_stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

def search_public_multi(username: str, limit: int):
    providers = [
        ("Instagram profiles (Bing index)", lambda: search_bing_instagram_profiles(username, limit)),
        ("Instagram profile (HikerAPI)", lambda: search_hikerapi_profile(username, limit)),
        ("GDELT", lambda: [{
            "title": str(a.get("title") or "")[:500],
            "url": str(a.get("url") or ""),
            "domain": str(a.get("domain") or "")[:255],
            "indexed_at": str(a.get("seendate") or "")[:40] or None,
            "provider": "GDELT",
            "snippet": "",
        } for a in search_gdelt(f'"{username}"', limit)]),
        ("Wikipedia", lambda: search_wikipedia(username, limit)),
        ("Wikidata", lambda: search_wikidata(username, limit)),
        ("GitHub", lambda: search_github_users(username, limit)),
    ]
    results, statuses, seen = [], [], set()
    for name, run in providers:
        try:
            rows = run()
            added = 0
            for row in rows[:limit]:
                url = str(row.get("url") or "").strip()
                title = str(row.get("title") or "").strip()
                parsed = urlparse(url)
                if not title or parsed.scheme != "https" or not parsed.hostname:
                    continue
                key = url.lower().split("#", 1)[0]
                if key in seen:
                    continue
                seen.add(key)
                results.append({**row, "status": "unreviewed_match"})
                added += 1
            statuses.append({"provider": name, "status": "ok", "items": added})
        except Exception as exc:
            # Partial results are useful; do not let one upstream failure hide the others.
            statuses.append({"provider": name, "status": "unavailable", "items": 0,
                             "reason": str(exc)[:240]})
    results.sort(key=lambda x: (x.get("provider") != "GDELT", x.get("title", "").lower()))
    return results[:limit * len(providers)], statuses


@app.post("/api/search/public")
def quick_public_search(payload: QuickSearchRequest, request: Request):
    """Stateless search across selected public indexes and public profile APIs."""
    client_key = request.client.host if request.client else "unknown"
    enforce_quick_search_limit(client_key)
    results, providers = search_public_multi(payload.username, payload.max_items)
    return {
        "username": payload.username,
        "searched_at": now_iso(),
        "provider_count": len(providers),
        "successful_provider_count": sum(p["status"] == "ok" for p in providers),
        "failed_provider_count": sum(p["status"] != "ok" for p in providers),
        "providers": providers,
        "items_found": len(results),
        "results": results,
        "notice": "این نتایج تطبیق متنی/نمایه‌ای هستند؛ هویت، مالکیت حساب یا ارتباط نتیجه با شخص را اثبات نمی‌کنند.",
        "coverage": "Bing-indexed Instagram profile URL candidates, GDELT news index (3 months), Wikipedia, Wikidata and public GitHub user search. Search-index matches do not confirm account existence or privacy status; unindexed accounts may not appear.",
        "attribution": [
            "https://www.gdeltproject.org/",
            "https://www.mediawiki.org/wiki/API",
            "https://docs.github.com/en/rest/search/search",
            "https://github.com/soxoj/maigret"
        ]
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
