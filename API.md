# AMORYG OSINT API — Alpha 0.9.1

The FastAPI service now serves the Persian web UI and a same-origin multi-source public search. It supports authenticated case/evidence management, public RSS/Atom collection, and stateless search across GDELT DOC 2.0, Wikipedia, Wikidata, and GitHub's public user-search API. It does **not** scrape Instagram or access private activity.

## Web UI
Open the Render service root URL. The browser calls `POST /api/search/public` on the same origin. No API token is shipped to the browser. The quick-search endpoint is stateless. GDELT and GitHub impose upstream rate limits; provider failures are reported independently and partial results are returned.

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
The multi-source endpoint queries public indexes/APIs only: GDELT DOC 2.0 (rolling three-month news window), Wikipedia, Wikidata, and GitHub public user search. It does not search the whole web or Instagram content. A username match is an unreviewed text match, not proof of identity, account ownership, or relevance. Open and assess each source manually. Results returned by the UI are not persisted.

Attribution: GDELT — https://www.gdeltproject.org/ ; MediaWiki API — https://www.mediawiki.org/wiki/API ; GitHub REST API — https://docs.github.com/en/rest/search/search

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


## Live multi-provider search

`POST /api/search/progress` accepts the same JSON body as `/api/search/public`:

    {"username":"example_user","max_items":25}

It returns Server-Sent Events (`text/event-stream`). Each `progress` event contains `completed`, `total`, `percent`, provider statuses, and accumulated results. The final `complete` event contains the full result set and summary. The percentage is the share of providers that have completed, including providers that returned an error; it is not a measure of global web coverage.

The Alpha 0.9.1 provider set contains 13 providers: Bing Instagram index, HikerAPI, Bing general web, GDELT, Wikipedia, Wikidata, GitHub, GitLab, Stack Overflow, Bluesky, Reddit, Sherlock, and Maigret. `provider_count` is the configured provider count; `successful_provider_count` and `failed_provider_count` report provider outcomes. Broad Bing results are filtered unless the exact handle appears in the URL, title, or snippet. Maigret and Sherlock are limited to public username checks; Maigret profile parsing is disabled. Neither engine is configured with cookies, authenticated sessions, proxies, or access-control bypasses.


## HikerAPI profile lookup (Alpha 0.9)

The public search aggregator includes HikerAPI's `GET /v1/user/by/username` provider. Configure `HIKERAPI_TOKEN` in Render Environment. The server sends it only in the `x-access-key` header; it is never sent to the browser. The adapter returns basic profile metadata and the public/private flag. It does not request posts, stories, messages, or follower/following lists. Each lookup consumes the HikerAPI account quota. If the key is missing, rejected, or rate-limited, the provider is reported unavailable while other providers continue. HTTP 402 means payment is required; check the account balance/plan in the HikerAPI dashboard. HikerAPI documents `GET /sys/balance` as a free, non-billed balance check. HTTP 402 does not by itself mean the key is invalid.
