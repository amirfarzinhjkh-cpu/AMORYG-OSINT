import os
os.environ.setdefault("API_TOKEN", "test-token")
os.environ.setdefault("DATABASE_PATH", "/tmp/amoryg-osint-tests.db")
os.environ.setdefault("PUBLIC_SOURCE_DOMAINS", "example.org")

from fastapi.testclient import TestClient
import app as api

client = TestClient(api.app)
AUTH = {"Authorization": "Bearer " + os.environ["API_TOKEN"]}

def setup_function():
    api.DB_PATH = "/tmp/amoryg-osint-tests.db"
    api.init_db()
    with api.db() as conn:
        conn.execute("DELETE FROM evidence")
        conn.execute("DELETE FROM cases")

def test_health_is_public():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["version"] == "0.9.1"

def test_frontend_is_served_by_api():
    page = client.get("/")
    assert page.status_code == 200
    assert "AMORYG OSINT" in page.text
    assert client.get("/script.js").status_code == 200
    assert client.get("/style.css").status_code == 200

def test_case_requires_auth_and_can_be_created():
    denied = client.post("/api/cases", json={"subject": "emmiss_seq"})
    assert denied.status_code == 401
    created = client.post("/api/cases", headers=AUTH, json={"subject": "@emmiss_seq"})
    assert created.status_code == 200
    payload = created.json()
    assert payload["subject"] == "emmiss_seq"
    assert payload["case_id"].startswith("AMY-")

def test_evidence_record_round_trip():
    created = client.post("/api/cases", headers=AUTH, json={"subject": "sample_user"})
    case_id = created.json()["case_id"]
    added = client.post(f"/api/cases/{case_id}/evidence", headers=AUTH, json={
        "claim_type": "fact", "field": "public_bio",
        "value": "Publicly displayed profile text",
        "source_url": "https://example.org/profile", "confidence": 80,
    })
    assert added.status_code == 200
    result = client.get(f"/api/cases/{case_id}", headers=AUTH)
    assert result.status_code == 200
    assert len(result.json()["evidence"]) == 1
    assert result.json()["metrics"]["sources"] == 1

def test_rss_collector_saves_public_feed_items(monkeypatch):
    created = client.post("/api/cases", headers=AUTH, json={"subject": "sample_user"})
    case_id = created.json()["case_id"]
    xml = """<?xml version="1.0"?>
    <rss version="2.0"><channel><title>Test</title>
      <item><title>Public headline</title><link>https://example.org/story/1</link>
      <description>Public summary text</description></item>
    </channel></rss>"""
    monkeypatch.setattr(api, "check_robots", lambda url: None)
    monkeypatch.setattr(api, "fetch_public_url", lambda url, allow_404=False: (200, "application/rss+xml", xml))
    response = client.post(f"/api/cases/{case_id}/collect/rss", headers=AUTH,
        json={"feed_url": "https://example.org/feed.xml", "max_items": 5})
    assert response.status_code == 200
    assert response.json()["items_added"] == 1
    stored = client.get(f"/api/cases/{case_id}", headers=AUTH).json()
    assert stored["evidence"][0]["field"] == "rss_item"

def test_public_search_saves_gdelt_hits(monkeypatch):
    created = client.post("/api/cases", headers=AUTH, json={"subject": "emmiss_seq"})
    case_id = created.json()["case_id"]
    monkeypatch.setattr(api, "search_gdelt", lambda query, max_records=25: [{
        "title": "Sample public article", "url": "https://example.org/article/1",
        "domain": "example.org", "seendate": "20261208120000",
    }])
    response = client.post(f"/api/cases/{case_id}/search/public?max_items=5", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["provider"] == "GDELT DOC 2.0"
    assert response.json()["items_added"] == 1
    stored = client.get(f"/api/cases/{case_id}", headers=AUTH).json()
    assert stored["evidence"][0]["field"] == "public_news_mention"

def test_quick_search_aggregates_public_providers(monkeypatch):
    monkeypatch.setattr(api, "search_bing_instagram_profiles", lambda username, limit: [])
    monkeypatch.setattr(api, "search_hikerapi_profile", lambda username, limit: [])
    monkeypatch.setattr(api, "search_gdelt", lambda query, max_records=25: [{
        "title": "Public headline", "url": "https://news.example.org/story",
        "domain": "news.example.org", "seendate": "20261208120000",
    }])
    monkeypatch.setattr(api, "search_wikipedia", lambda username, limit: [{
        "title": "Example encyclopedia page", "url": "https://en.wikipedia.org/?curid=123",
        "domain": "en.wikipedia.org", "provider": "Wikipedia", "snippet": "Public page",
    }])
    monkeypatch.setattr(api, "search_wikidata", lambda username, limit: [{
        "title": "Example entity", "url": "https://www.wikidata.org/wiki/Q123",
        "domain": "wikidata.org", "provider": "Wikidata", "snippet": "Entity description",
    }])
    monkeypatch.setattr(api, "search_github_users", lambda username, limit: [{
        "title": "GitHub profile: emmiss_seq", "url": "https://github.com/emmiss_seq",
        "domain": "github.com", "provider": "GitHub", "snippet": "Public profile",
    }])
    response = client.post("/api/search/public", json={"username": "@emmiss_seq"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["items_found"] == 4
    assert payload["provider_count"] == 6
    assert {x["provider"] for x in payload["results"]} == {"GDELT", "Wikipedia", "Wikidata", "GitHub"}
    assert all(x["status"] == "unreviewed_match" for x in payload["results"])
    bad = client.post("/api/search/public", json={"username": "bad username"})
    assert bad.status_code == 422


def test_quick_search_returns_partial_results_if_provider_fails(monkeypatch):
    monkeypatch.setattr(api, "search_bing_instagram_profiles", lambda username, limit: [])
    monkeypatch.setattr(api, "search_hikerapi_profile", lambda username, limit: [])
    monkeypatch.setattr(api, "search_gdelt", lambda query, max_records=25: [])
    monkeypatch.setattr(api, "search_wikipedia", lambda username, limit: [])
    monkeypatch.setattr(api, "search_wikidata", lambda username, limit: [])
    monkeypatch.setattr(api, "search_github_users", lambda username, limit: (_ for _ in ()).throw(RuntimeError("upstream unavailable")))
    response = client.post("/api/search/public", json={"username": "sample_user"})
    assert response.status_code == 200
    assert response.json()["provider_count"] == 6
    assert response.json()["successful_provider_count"] == 5
    assert response.json()["failed_provider_count"] == 1
    assert response.json()["providers"][-1]["status"] == "unavailable"



def test_progress_stream_reports_completed_providers(monkeypatch):
    empty = lambda *args, **kwargs: []
    for name in [
        "search_bing_instagram_profiles", "search_hikerapi_profile", "search_bing_web_mentions",
        "search_gdelt", "search_wikipedia", "search_wikidata",
        "search_github_users", "search_gitlab_users",
        "search_stackoverflow_users", "search_bluesky_actors",
        "search_reddit_profile", "search_sherlock_accounts",
    ]:
        monkeypatch.setattr(api, name, empty)
    async def empty_maigret(username, limit):
        return []
    monkeypatch.setattr(api, "search_maigret_accounts", empty_maigret)
    response = client.post("/api/search/progress", json={"username": "sample_user"})
    assert response.status_code == 200
    assert "event: progress" in response.text
    assert "event: complete" in response.text
    assert '"percent": 100' in response.text
    assert '"total": 13' in response.text
    assert '"provider_count": 13' in response.text
    assert '"successful_provider_count": 13' in response.text


def test_new_public_adapters_normalize_only_public_profile_results(monkeypatch):
    monkeypatch.setattr(api, "_public_json_get", lambda host, url, params: [
        {"username": "sample_user", "web_url": "https://gitlab.com/sample_user"}
    ] if host == "gitlab.com" else {
        "items": [{"display_name": "sample_user", "link": "https://stackoverflow.com/users/123/sample-user"}]
    })
    gitlab = api.search_gitlab_users("sample_user", 10)
    stack = api.search_stackoverflow_users("sample_user", 10)
    assert gitlab[0]["url"] == "https://gitlab.com/sample_user"
    assert stack[0]["domain"] == "stackoverflow.com"


def test_bing_web_mentions_discards_unrelated_results(monkeypatch):
    class FakeResponse:
        status_code = 200
        content = b"<rss/>"
    class FakeClient:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def get(self, *args, **kwargs): return FakeResponse()
    class Entry(dict):
        pass
    class Feed:
        entries = [
            Entry(link="https://www.clever.com/", title="Clever company", description="Education technology"),
            Entry(link="https://example.org/profile", title="Emmiss_seq profile", description="Public profile reference"),
        ]
    monkeypatch.setattr(api.httpx, "Client", FakeClient)
    monkeypatch.setattr(api, "ensure_public_host", lambda host: None)
    monkeypatch.setattr(api.feedparser, "parse", lambda content: Feed())
    results = api.search_bing_web_mentions("Emmiss_seq", 10)
    assert len(results) == 1
    assert results[0]["url"] == "https://example.org/profile"


def test_hikerapi_402_has_billing_specific_message(monkeypatch):
    class FakeResponse:
        status_code = 402
        content = b"{}"
    class FakeClient:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def get(self, *args, **kwargs): return FakeResponse()
    monkeypatch.setattr(api.httpx, "Client", FakeClient)
    monkeypatch.setenv("HIKERAPI_TOKEN", "test-secret")
    import pytest
    with pytest.raises(RuntimeError, match="payment required"):
        api.search_hikerapi_profile("sample_user", 5)
