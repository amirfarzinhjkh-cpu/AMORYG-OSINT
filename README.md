# AMORYG OSINT

A privacy-conscious public-source research workspace with a case/evidence API.

## Current release

**Alpha 0.9.1 — 13-source public search, HikerAPI profile lookup, Maigret + Sherlock engines, exact-handle filtering for broad Bing results, and corrected provider diagnostics.**

The repository now contains:
- A Persian RTL browser UI served by FastAPI, with same-origin search and JSON export.
- A FastAPI backend (app.py) for creating, viewing, and deleting cases and adding evidence records.
- SQLite persistence, bearer-token authentication, input validation, and an HTTPS-only evidence-source URL policy.
- A Render blueprint (render.yaml) with a persistent disk and generated API token.
- API setup and endpoint documentation in API.md.

The Persian RTL browser UI is wired to the same-origin FastAPI search endpoint. Alpha 0.9.1 streams real provider completion events to the UI, resolves the Maigret dataset from its installed package resources, gives HikerAPI HTTP 402 a billing-specific diagnostic, and filters unrelated broad Bing results. Alpha 0.9 adds HikerAPI Instagram profile lookup, Bing general web, GitLab, Stack Overflow, Bluesky, Reddit, plus the Maigret and Sherlock open-source username-search engines. Maigret is configured with a capped site set, low concurrency, no recursive search, and profile parsing disabled. Sherlock is limited to a curated public-site subset, without proxy or bypass configuration. Results are leads only; public-profile checks do not establish identity. The Instagram adapter searches indexed profile URLs only and does not access private content.

## Integrated open-source projects and attribution

- [Maigret](https://github.com/soxoj/maigret) — MIT; capped public-site username checks, with profile parsing disabled.
- [Sherlock](https://github.com/sherlock-project/sherlock) — MIT; curated public-site username checks, with no proxy or access-control bypass configuration.
- [WhatsMyName](https://github.com/WebBreacher/WhatsMyName) — reference dataset for future adapter evaluation only; the upstream project is archived and its detections can become stale.

The Maigret and Sherlock packages are installed from their published PyPI releases. No third-party source files are copied into this repository; retain their licenses and notices as required by their distributions.

## Search providers

HikerAPI Instagram profile lookup, Bing Instagram index, Bing general web, GDELT, Wikipedia, Wikidata, GitHub, GitLab, Stack Overflow, Bluesky, Reddit, Sherlock, and Maigret. Some providers can be unavailable or rate-limited independently. The progress indicator counts provider completions, not the percentage of all data on the internet searched. `provider_count` is the number of configured providers in that response; `successful_provider_count` and `failed_provider_count` distinguish successful and unavailable providers. Broad Bing results are retained only when the exact queried handle appears in the URL, title, or snippet.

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
5. Alpha 0.7: Bing RSS search for indexed Instagram profile URL candidates — implemented.
6. Alpha 0.8: 12 public search providers, Maigret + Sherlock engines, and SSE progress — implemented; live availability varies.
7. Next: provider-level evidence provenance, improved false-positive review, and a persistent search history.

## Licensing

No third-party source code has been copied into this repository. Review licenses and preserve required notices before adding dependencies or derived code.
