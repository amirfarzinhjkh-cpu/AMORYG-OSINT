# AMORYG OSINT

A privacy-conscious, public-source research workspace for analyzing publicly accessible social-media information.

## Project status

**Prototype — Phase 0 (repository initialization).**

The first release is intended to accept a public profile URL or username as a case input, record the source and retrieval time for each observation, and produce a structured report with confidence labels. The sample input used during UI design is `emmiss_seq`; it is not a request to investigate that account.

## Intended scope

- Public profile metadata that is available without bypassing access controls
- Public posts and captions that can be lawfully accessed
- Public links and explicitly public engagement signals, where a source makes them available
- Evidence records with source URL, capture time, and confidence
- Exportable JSON/CSV reports

## Out of scope

- Private messages, private likes, story replies, hidden activity, or private-account content
- Login/session theft, phishing, credential collection, cookie extraction, or access-control bypass
- Doxxing, sensitive personal-data enrichment, covert tracking, or harassment
- Circumventing platform rate limits or anti-abuse controls

A username alone does not grant access to private activity. The tool must clearly distinguish verified public observations from inference and unknown data.

## Planned architecture

1. **Input & validation** — normalize a username/profile URL and validate the target format.
2. **Public-source adapters** — retrieve only data exposed through permitted public interfaces or user-authorized exports.
3. **Evidence store** — retain source URL, timestamp, field, value, and confidence.
4. **Analysis layer** — summarize public content and identify patterns without presenting speculation as fact.
5. **Report UI** — show findings, provenance, limitations, and export options.

## Security requirements

- Keep the repository private during development.
- Never commit API keys, access tokens, cookies, or personal credentials.
- Require authentication before any hosted deployment.
- Apply request throttling, input validation, and audit logging.
- Minimize retention of personal data and provide deletion controls.

## Licensing

The project may evaluate third-party open-source components. Before incorporating any dependency or source code, review its license and preserve required notices and source disclosures. No third-party code has been copied into this repository yet.
