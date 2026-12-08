# AMORYG OSINT

A privacy-conscious public-source research workspace with a case/evidence API.

## Current release

**Alpha 0.7 — indexed Instagram profile discovery plus multi-source public search, case/evidence and RSS/Atom collection.**

The repository now contains:
- A Persian RTL browser UI served by FastAPI, with same-origin search and JSON export.
- A FastAPI backend (app.py) for creating, viewing, and deleting cases and adding evidence records.
- SQLite persistence, bearer-token authentication, input validation, and an HTTPS-only evidence-source URL policy.
- A Render blueprint (render.yaml) with a persistent disk and generated API token.
- API setup and endpoint documentation in API.md.

The Persian RTL browser UI is wired to the same-origin FastAPI search endpoint. Alpha 0.7 adds a Bing RSS adapter that searches only search-engine-indexed Instagram profile URLs. It does not fetch Instagram pages, bypass login, or access private content. A returned URL is only a candidate: the account may have changed, been removed, or be unindexed, and its privacy status is not verified.

## Intended scope

- Public information that can be accessed without bypassing access controls
- Evidence records with source URL, observation timestamp, claim type, confidence, and notes
- Explicit separation of fact, inference, and unknown
- Exportable structured case data
- User-controlled deletion of cases

## Out of scope

- Private messages, private likes, story replies, hidden activity, or private-account content
- Login/session theft, phishing, credential collection, cookie extraction, or access-control bypass
- Doxxing, sensitive personal-data enrichment, covert tracking, or harassment
- Circumventing platform rate limits or anti-abuse controls

A username alone does not grant access to private activity. Confidence is an assessment, not proof; conclusions must remain traceable to sources.

## Deploy

See API.md for Render deployment, authentication, and local setup. Set a strong secret API_TOKEN; never commit credentials or tokens. Configure CORS_ORIGINS to the exact frontend origin before connecting a browser client.

## Roadmap

1. Alpha 0.1: UI foundation and demo case flow — complete.
2. Alpha 0.2: Case/evidence API, SQLite persistence, authentication, deployment blueprint — implemented; requires deployment testing.
3. Alpha 0.5: Same-origin frontend and stateless public search — implemented.
4. Alpha 0.6: Multi-source public index adapters — implemented; live provider availability varies.
5. Alpha 0.7: Bing RSS search for indexed Instagram profile URL candidates — implemented; does not verify account privacy or access private content.
6. Next: provenance-aware case review, stronger matching, and more permitted public data sources.

## Licensing

No third-party source code has been copied into this repository. Review licenses and preserve required notices before adding dependencies or derived code.
