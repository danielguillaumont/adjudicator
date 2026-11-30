# ADR 0005: Request guards for the local API

- Status: accepted
- Date: 2026-11-30

## Context

The API has no login: it binds to `127.0.0.1` and is meant for one owner on one machine. Binding to loopback doesn't stop a web page in the owner's browser from reaching it:

- **Cross-site requests.** Any site can submit an HTML form (including a multipart file upload) to `http://127.0.0.1:8400/api/runs`. Browsers send such "simple" requests without a CORS preflight, so CORS alone doesn't block the write.
- **DNS rebinding.** A hostile domain can resolve to `127.0.0.1` and then read API responses as same-origin.

## Decision

- Every write (`POST`, `PUT`, `PATCH`, `DELETE`) must carry an `X-Adjudicator-Client` header; otherwise it gets 403. A custom header forces a preflight, and the API's CORS policy only allows the configured web origins. The web app adds the header in `uploadRun`, and the Next.js proxy forwards it. CLI commands don't use HTTP.
- `TrustedHostMiddleware` only answers to the hosts in `ADJ_ALLOWED_HOSTS` (default `127.0.0.1`, `localhost`, and `api` for the Compose network). Other `Host` headers get 400.
- The web proxy refuses bodies over 51 MB before reading them, and the API caps uploads at 50 MB.

## Consequences

- A script calling the API directly must send the header: `curl -H "X-Adjudicator-Client: script" …`.
- Serving the API under another host name means adding it to `ADJ_ALLOWED_HOSTS`.
- These guards don't replace authentication. Ingest tokens (Phase 12) add authentication for remote writes.
