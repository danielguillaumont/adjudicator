# Sign-in methods and Secure Score

Two read-only collections, each with its own command and permission ([graph-permissions.md](graph-permissions.md)). Design: [ADR 0036](adr/0036-authentication-methods-and-secure-score.md).

## Authentication methods

```powershell
adj collect auth-methods --tenant harbourline.example --client-id <app-id> --certificate .\reader.pem
```

Needs `Policy.Read.AuthenticationMethod`. Each snapshot lists which methods are on and for whom ("SMS: on for all users except group Reception."); each new snapshot shows what changed ("SMS: on → off"). Identical collections aren't stored twice. SMS and voice call are marked "can be intercepted" when on.

## Microsoft Secure Score

```powershell
adj collect secure-score --tenant harbourline.example --client-id <app-id> --certificate .\reader.pem
```

Needs `SecurityEvents.Read.All` (and, for delegated sign-in, the Security Reader role). Microsoft keeps 90 days; Adjudicator keeps every day it has collected, so run it at least every 90 days (a scheduled task is fine). A day already kept never changes.

The score is Microsoft's number, shown as reported ("405.25 of 612 points"). It doesn't set any control's status.

## Importing a saved collection

Both commands take `--save FILE`. `adj posture import FILE` stores a saved file later, on another machine if you like.

## In writs

`configuration/authentication-and-secure-score.json` holds the methods at the end of the period, each change within it, and the period's score days. The summary page has a "Sign-in methods and Secure Score" section.

## Checks

Custom checks can target `auth_methods` ([checks.md](checks.md)). The built-in CHK-AM-01 fails while SMS or voice call is on.
