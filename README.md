# Adjudicator

**Tamper-evident security evidence for Microsoft 365.**

Maester and ScubaGear tell you whether your Microsoft 365 tenant is configured correctly today. Adjudicator proves it *was* configured correctly for the whole audit period: tamper-evident, mapped to controls, signed off by a human, and ready to hand to an auditor.

**Excommunicado** (access reviews), its access-review module, reviews admins, guests, groups and app permissions from Microsoft Graph and puts every decision on the record.

> Status: under active development towards v1.0. See [`docs/progress.md`](docs/progress.md).

## Quick start

```bash
docker compose up --build
```

Open <http://127.0.0.1:3000>. Everything binds to `127.0.0.1`. Manual setup (PowerShell and bash) is in [`docs/development.md`](docs/development.md).

## Documentation

- [Statuses and how they are computed](docs/statuses.md)
- [Development and the local check](docs/development.md)
- [Architecture decisions](docs/adr/)
- [Design system](docs/product/design-system.md)

## Origins

Started as The Continental, a career evidence tracker (v0.1–v0.3). Its releases and tags remain as the project's origin story; its documents are in [`docs/archive/continental/`](docs/archive/continental/).
