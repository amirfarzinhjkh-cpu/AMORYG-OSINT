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
