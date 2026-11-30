# Identity snapshots

Identity snapshots are part of Excommunicado (access reviews). A snapshot records who held which access in a Microsoft 365 tenant at one moment:

- members and guests;
- directory roles: active, and eligible through PIM where the licence allows it;
- group memberships and owners;
- enterprise apps, with their Microsoft Graph app permissions and delegated permission grants;
- app registrations, with their owners and credential expiry dates.

Snapshots are the input to access reviews (Phase 10). On their own, they answer two questions: "who has privileged access?" and "what changed since last time?".

## Taking a snapshot

```text
adj collect identity --tenant harbourline.example
```

Collection is read-only. To set up the app registration or device-code sign-in, see [graph-permissions.md](graph-permissions.md). Options:

| Option | Meaning |
| --- | --- |
| `--certificate PATH` | Sign in as the app registration with a PEM certificate. Default: `ADJ_GRAPH_CERTIFICATE`. |
| `--device-code` | Sign in as yourself in a browser instead. |
| `--client-id ID` | The app (client) ID. Default: `ADJ_GRAPH_CLIENT_ID`. |
| `--save PATH` | Also write the raw, unredacted snapshot to a file. |

`adj import identity PATH` stores a snapshot saved earlier with `--save`. Storing is idempotent: the same snapshot twice is stored once.

The demo (`adj demo seed --apply`) replays three recorded, fictional snapshots of Harbourline Dental Group through the real collector.

## What a snapshot holds

Each snapshot is normalised into three kinds of record:

- **Principals** are members, guests, apps (service principals) and groups.
- **Resources** are directory roles, groups, app permissions and delegated scopes. Each is marked **privileged** or not:
  - a directory role is privileged when Microsoft labels it "Privileged" (Global Administrator, Privileged Role Administrator, Security Administrator and so on);
  - an app permission is privileged when it can write to the directory, mail, files or policy (for example `Directory.ReadWrite.All` or `Mail.Send`).
- **Access grants** link a principal to a resource, with an assignment type:

  | Type | Meaning |
  | --- | --- |
  | Active role | A permanent directory role assignment. |
  | Eligible role (PIM) | The role can be activated through PIM. |
  | Member | Group membership. |
  | Owner | Ownership of a group or app registration. |
  | App permission | An application permission granted to an app. |
  | Delegated permission | A scope an app can use on users' behalf. |

Each grant has a **fingerprint**: a SHA-256 over the principal, resource, assignment type and scope. The same access has the same fingerprint in every snapshot.

## Complete, partial and unknown

- **Partial:** a section couldn't be read, usually because a permission wasn't granted. The snapshot is stored, marked partial, and says which permission is missing. A missing `User.Read.All` stops collection entirely.
- **Unknown:** the tenant's licence doesn't provide the data. Sign-in activity needs Entra ID P1; PIM needs P2. The snapshot says so, with the reason.
- **No sign-in recorded:** the licence is there, but Microsoft Entra has no sign-in for that person. This is not reported as "never signed in", because Entra keeps a limited history.

## Comparing snapshots

The **Snapshots** screen compares any two snapshots and lists the grants that were added and removed, privileged ones first. By default it compares the newest snapshot with the one before it. The same diff is available from `GET /api/identity/diff?from=&to=`.

In the demo, the diff from 15 October to 27 November shows the new Global Administrator added on day 70.

## Redaction

Nothing that identifies a person leaves the API:

| Data | Shown as |
| --- | --- |
| UPNs and mail addresses | `user-…` tokens, the same as in Maester details |
| People's display names | `name-…` tokens |
| Object IDs | `id-…` tokens |
| Group and app names | Readable, with any UPN or ID inside them redacted |

To find out who a token is, run `adj identity whois user-3f9a…` on the machine that holds the data. The web app and API can't resolve tokens.

## API

| Endpoint | Returns |
| --- | --- |
| `GET /api/identity/snapshots` | Snapshots, newest first, with counts and gaps. |
| `GET /api/identity/snapshots/{id}` | Privileged roles and holders, apps (owners, permissions, expiring credentials), guests by home domain. |
| `GET /api/identity/snapshots/{id}/grants?privileged=&kind=` | Every grant, optionally only privileged ones or one principal kind. |
| `GET /api/identity/diff?from=&to=` | Grants added and removed. Default: the newest two snapshots. |
