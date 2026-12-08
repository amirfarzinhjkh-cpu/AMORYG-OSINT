# AMORYG OSINT API — Alpha 0.4

The backend supports case management, evidence tracking, public RSS/Atom feeds, and public news-index search through GDELT DOC 2.0. It does **not** scrape Instagram or access private activity.

## Deploy

1. Deploy with the repository's `render.yaml`.
2. Keep the generated `API_TOKEN` secret.
3. `CORS_ORIGINS` should be set to the exact HTTPS frontend origin when the UI is connected.
4. The free Render service uses ephemeral SQLite storage; cases may disappear after restart or redeploy.

## Authentication

All case, evidence, RSS, and public-search endpoints require `Authorization: Bearer YOUR_API_TOKEN`. `GET /api/health` is public.

## Endpoints

- `GET /api/health` — service health and version.
- `POST /api/cases` — create a case. JSON: `{ "subject": "public_username" }`.
- `GET /api/cases/{case_id}` — read a case and its evidence.
- `POST /api/cases/{case_id}/evidence` — add a reviewed evidence record.
- `POST /api/cases/{case_id}/search/public?max_items=25` — search the exact username phrase in GDELT's public news index (last 3 months).
- `POST /api/cases/{case_id}/collect/rss` — collect a manually supplied public RSS/Atom feed on an allowlisted domain.
- `DELETE /api/cases/{case_id}` — delete a case and its evidence.

## Automatic public news search

Create a case, then call:

```http
POST /api/cases/CASE_ID/search/public?max_items=25
Authorization: Bearer YOUR_API_TOKEN
```

The service searches the exact username phrase using GDELT DOC 2.0, stores matching article titles, URLs, source domains and indexed dates, and de-duplicates URLs per case. The endpoint makes one search request and observes a five-second minimum interval between GDELT requests. GDELT may throttle requests; a rate-limit response is reported rather than bypassed.

GDELT indexes public online news, not the entire web and not Instagram. A matching username is not proof that an article concerns the account owner. Results must be manually reviewed. Search coverage is limited to GDELT's rolling three-month article index.

Attribution: GDELT Project — https://www.gdeltproject.org/

## RSS/Atom collection

Request:

```json
{
  "feed_url": "https://feeds.bbci.co.uk/news/rss.xml",
  "max_items": 10
}
```

The collector requires bearer authentication and an existing case. It permits HTTPS only on `PUBLIC_SOURCE_DOMAINS`, rejects private/reserved IP addresses, blocks redirects, caps responses at 2 MB, checks robots.txt, and de-duplicates item URLs. Do not use a feed unless its provider permits the intended access.

## Evidence interpretation

Each record distinguishes `fact`, `inference`, and `unknown`. A public index hit proves only that the index returned a result; it does not prove identity, ownership, or the truth of an article's claims. Confidence is a review estimate, not proof.

Never use this tool to collect private, sensitive, unlawfully obtained, or unrelated identifying information. Do not attempt to bypass access controls.

## Local run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn app:app --reload
```

Open `/docs` for the interactive API reference.
