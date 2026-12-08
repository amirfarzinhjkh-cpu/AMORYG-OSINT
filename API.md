# AMORYG OSINT API — Alpha 0.5

The FastAPI service now serves the Persian web UI and a same-origin public-news search. It supports authenticated case/evidence management, public RSS/Atom collection, and public news-index search through GDELT DOC 2.0. It does **not** scrape Instagram or access private activity.

## Web UI
Open the Render service root URL. The browser calls `POST /api/search/public` on the same origin. No API token is shipped to the browser. The quick-search endpoint is stateless and uses GDELT's shared process-wide cooldown; do not treat it as an unrestricted high-volume search service.

## Authentication
All case, evidence, RSS, and case-specific public-search endpoints require `Authorization: Bearer YOUR_API_TOKEN`. `GET /api/health` and the stateless `POST /api/search/public` UI endpoint are public. Keep `API_TOKEN` secret.

## Endpoints
- `GET /` — Persian web UI.
- `GET /api/health` — health and version.
- `POST /api/search/public` — stateless UI search. JSON: `{"username":"emmiss_seq","max_items":25}`.
- `POST /api/cases` — create authenticated case.
- `GET /api/cases/{case_id}` — read case and evidence.
- `POST /api/cases/{case_id}/evidence` — add reviewed evidence.
- `POST /api/cases/{case_id}/search/public?max_items=25` — save GDELT hits to a case.
- `POST /api/cases/{case_id}/collect/rss` — collect a supplied public RSS/Atom feed on an allowlisted domain.
- `DELETE /api/cases/{case_id}` — delete a case and evidence.

## Search coverage and interpretation
GDELT DOC 2.0 searches public online news indexed during the rolling three-month window. It does not search the whole web or Instagram content. A username match is an unreviewed text match, not proof of identity, account ownership, or relevance. Open and assess each source manually. Results returned by the UI are not persisted.

Attribution: GDELT Project — https://www.gdeltproject.org/

## RSS/Atom collection
HTTPS only on `PUBLIC_SOURCE_DOMAINS`; private/reserved IPs are rejected, redirects disabled, responses capped at 2 MB, robots.txt checked, and item URLs deduplicated. Use only feeds whose providers permit the intended access.

## Storage
The free Render service uses ephemeral SQLite storage. Cases may disappear after restart or redeploy; the UI quick-search does not save results.

## Local run
```bash
pip install -r requirements.txt
export API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn app:app --reload
```
