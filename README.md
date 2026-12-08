# AMORYG OSINT

A privacy-conscious public-source research workspace with a case/evidence API.

## Current release

**Alpha 0.3 — case/evidence backend plus allowlisted public RSS/Atom collection.**

The repository now contains:
- A Persian RTL browser prototype (index.html, style.css, script.js) with a demo case flow.
- A FastAPI backend (app.py) for creating, viewing, and deleting cases and adding evidence records.
- SQLite persistence, bearer-token authentication, input validation, and an HTTPS-only evidence-source URL policy.
- A Render blueprint (render.yaml) with a persistent disk and generated API token.
- API setup and endpoint documentation in API.md.

The browser prototype still runs in demo/local mode; it is not yet wired to the backend. The backend does not scrape Instagram or fetch profile content. Evidence is entered by an authorized operator from lawful public sources.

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
3. Alpha 0.3: Connect the frontend to the authenticated API and add evidence-entry/report screens.
4. Alpha 0.4: Review and integrate permitted public-source adapters only.
5. Alpha 0.5: Analysis and provenance-aware reporting.

## Licensing

No third-party source code has been copied into this repository. Review licenses and preserve required notices before adding dependencies or derived code.
