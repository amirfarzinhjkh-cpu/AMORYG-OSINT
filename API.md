# AMORYG OSINT API — Alpha 0.2

This backend manages research cases and evidence records. It does **not** collect Instagram data, crawl profiles, or access private activity.

## Deploy

1. Import this repository into Render using `render.yaml`.
2. Set `CORS_ORIGINS` to the exact HTTPS origin of the frontend. Do not use `*` for a credentialed or private workspace.
3. Keep the generated `API_TOKEN` secret. Do not commit it or paste it into public issues.
4. The SQLite database is stored on the mounted persistent disk.

## Authentication

All case and evidence endpoints require `Authorization: Bearer YOUR_API_TOKEN`. `/api/health` is public and returns service status only.

## Endpoints

- `GET /api/health` — health check.
- `POST /api/cases` — create a case. JSON: `{ "subject": "public_username" }`.
- `GET /api/cases/{case_id}` — read a case and its evidence.
- `POST /api/cases/{case_id}/evidence` — add an evidence record.
- `DELETE /api/cases/{case_id}` — delete a case and its evidence.

Evidence JSON example:

```json
{
  "claim_type": "fact",
  "field": "public_bio",
  "value": "Text visibly present on a public profile",
  "source_url": "https://example.org/public-source",
  "observed_at": "2026-12-08T12:00:00Z",
  "confidence": 90,
  "notes": "Directly observed; source retained for review."
}
```

`claim_type` must be `fact`, `inference`, or `unknown`. Confidence is a documented assessment, not proof. Source URLs must use HTTPS. Do not enter private, sensitive, unlawfully obtained, or identifying information unrelated to a legitimate public-interest purpose.

## Local run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn app:app --reload
```

Open `/docs` for the interactive API reference. Never expose a development server publicly without authentication and appropriate access controls.


## Public RSS/Atom collection (Alpha 0.3)

The API can automatically collect items from an RSS/Atom feed that belongs to a domain listed in `PUBLIC_SOURCE_DOMAINS`.

Endpoint: `POST /api/cases/{case_id}/collect/rss`

Request:
```json
{
  "feed_url": "https://news.google.com/rss/search?q=example&hl=en-US&gl=US&ceid=US:en",
  "max_items": 10
}
```

The collector:
- Requires bearer-token authentication and an existing case.
- Allows only HTTPS URLs on the explicit `PUBLIC_SOURCE_DOMAINS` allowlist.
- Rejects private/reserved IP addresses, blocks redirects, and caps responses at 2 MB.
- Checks the feed URL against the host's robots.txt before collection (a missing robots.txt is treated as no published restriction; other retrieval errors fail closed).
- Reads at most 20 RSS/Atom items per request and de-duplicates item URLs per case.
- Stores the article title and summary with the public item URL and collection timestamp.

This is public-web feed collection, not Instagram scraping. A username is used as a search term only if an operator builds a feed URL containing it; results may be unrelated and must be reviewed. The collector confirms what a feed published, not the truth of the underlying article. Free Render instances use ephemeral local storage, so SQLite data may be lost on restart or redeploy; use persistent storage or managed Postgres before relying on long-term records.
