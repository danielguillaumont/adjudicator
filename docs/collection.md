# Continuous collection

Adjudicator can collect evidence on a schedule:

- **Maester and ScubaGear results:** `collectors/Invoke-AdjudicatorCollection.ps1` runs the tool and uploads its JSON with an **ingest token**.
- **Identity snapshots:** `adj collect identity` (see [graph-permissions.md](graph-permissions.md)), scheduled the same way.
- **Alerts:** each import and snapshot also sends new alerts ([alerts.md](alerts.md)). Schedule `adj alerts run` daily for the time-based ones.

Nothing here changes your tenant. The tools read it with their own sign-in, exactly as when you run them by hand.

## Ingest tokens

Create one in the app: **Setup → Collection → New ingest token**. Name it after the collector that will use it.

- It is **shown once**. Only an Argon2 hash is stored.
- It can **upload runs for this tenant and nothing else**. Any other request that carries it is refused with `403`, so it can't read anything.
- Revoke it on the same screen. Creating and revoking are recorded in the ledger (evidence history), and each run it uploads names the token.

The API endpoint is `POST /api/ingest/runs`. It takes multipart fields `tool` (`maester` or `scubagear`) and `file`, plus the headers `Authorization: Bearer <token>` and `X-Adjudicator-Client: <name>`. It answers with the run ID only.

## The collector script

The script works in Windows PowerShell 5.1 and PowerShell 7. Maester, ScubaGear and/or Prowler must already be installed and able to sign in.

**1. Store the token for your Windows account.** `Export-Clixml` protects it with DPAPI, so only your account on this machine can read it.

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.adjudicator" | Out-Null
Read-Host -AsSecureString 'Ingest token' | Export-Clixml "$env:USERPROFILE\.adjudicator\ingest-token.xml"
```

**2. Run it once by hand.**

```powershell
.\collectors\Invoke-AdjudicatorCollection.ps1 -AdjudicatorUrl http://127.0.0.1:3000 -Tool Maester -TokenPath "$env:USERPROFILE\.adjudicator\ingest-token.xml"
```

| Parameter | Meaning |
| --- | --- |
| `-Tool` | `Maester`, `ScubaGear`, `Prowler`, `Both` (Maester and ScubaGear) or `All` (all three). |
| `-MaesterTestsPath` | The folder with your Maester tests (`Install-MaesterTests`). |
| `-ScubaProductNames` | Default: `aad, defender, exo, sharepoint, teams`. |
| `-ScubaParameters` | Extra `Invoke-SCuBA` parameters, e.g. `@{ AppID = '…'; CertificateThumbprint = '…'; Organization = 'harbourline.example' }` for non-interactive sign-in. |
| `-ProwlerArguments` | Sign-in arguments for `prowler m365`. Default: `--az-cli-auth`. For a scheduled task, use certificate sign-in: `@('--certificate-auth', '--certificate-path', 'C:\certs\prowler.pfx', '--tenant-id', '<tenant id>')`. Exit code 3 (some checks failed) is a normal result. |
| `-ResultFile` | Upload an existing results file instead of running the tool. |
| `-OutputFolder` | Where results are written. Default: a folder under your temp directory. |

The token can also come from the `ADJ_INGEST_TOKEN` environment variable. The script never prints it. It refuses plain `http://` to any host other than this machine, and it stops at the first failed upload with the API's reason.

On Linux or macOS with PowerShell 7, `Export-Clixml` doesn't encrypt. Use `ADJ_INGEST_TOKEN` from a secret store instead.

**3. Schedule it** as a Windows Scheduled Task, running as your account (DPAPI ties the token file to it):

```powershell
$script = (Resolve-Path .\collectors\Invoke-AdjudicatorCollection.ps1).Path
$arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$script`" -AdjudicatorUrl http://127.0.0.1:3000 -Tool Both -TokenPath `"$env:USERPROFILE\.adjudicator\ingest-token.xml`""
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments
$trigger = New-ScheduledTaskTrigger -Daily -At 5:15am
Register-ScheduledTask -TaskName 'Adjudicator collection' -Action $action -Trigger $trigger -Description 'Maester and ScubaGear to Adjudicator'
```

Interactive sign-in can't happen in a scheduled task. Set up certificate sign-in for each tool first: `Connect-Maester` with a certificate, and the ScubaGear `AppID`, `CertificateThumbprint` and `Organization` parameters.

**Identity snapshots and alerts** are scheduled the same way. Both run on the Adjudicator machine with the `adj` CLI; no token is needed:

```powershell
$adj = (Get-Command adj).Source
Register-ScheduledTask -TaskName 'Adjudicator identity snapshot' -Trigger (New-ScheduledTaskTrigger -Daily -At 5:45am) -Action (New-ScheduledTaskAction -Execute $adj -Argument 'collect identity --tenant harbourline.example')
Register-ScheduledTask -TaskName 'Adjudicator alerts' -Trigger (New-ScheduledTaskTrigger -Daily -At 6:00am) -Action (New-ScheduledTaskAction -Execute $adj -Argument 'alerts run')
```

On Linux, use cron or a systemd timer:

```bash
15 5 * * * pwsh -NoProfile -File /opt/adjudicator/collectors/Invoke-AdjudicatorCollection.ps1 -AdjudicatorUrl http://127.0.0.1:3000 -Tool Maester
45 5 * * * adj collect identity --tenant harbourline.example
0 6 * * * adj alerts run
```

## GitHub Actions (example)

`examples/github-actions/collect.yml` runs Maester in GitHub Actions with **workload identity federation**: GitHub's OIDC token is exchanged for a Microsoft Entra token, so no client secret exists anywhere. It then uploads with the collector. It is an example, not part of this repository's CI. Read its header before copying it, and pin the action and module versions you have reviewed.

A GitHub-hosted runner must reach Adjudicator over the internet. That means exposing it, which needs the next section first.

## Exposing Adjudicator to collectors on other machines

By default Adjudicator listens on `127.0.0.1` only, with no sign-in. Before anything else can reach it:

1. **Create the owner and turn sign-in on.**

   PowerShell:

   ```powershell
   adj owner set-password            # prompts twice; at least 12 characters
   $env:ADJ_REQUIRE_LOGIN = "1"
   ```

   bash:

   ```bash
   adj owner set-password
   export ADJ_REQUIRE_LOGIN=1
   ```

   `adj serve` refuses a non-loopback `--host` until sign-in is on.

2. **Put HTTPS in front**, with a reverse proxy that you already run. Add its host name to `ADJ_ALLOWED_HOSTS`, and set `ADJ_PUBLIC_URL` so links in alerts point there.
3. **Expose as little as possible.** Collectors only need `POST /api/ingest/runs`. If your proxy can, publish only that path to the internet and keep the app itself internal.

With sign-in on:

- every page and API call needs the owner's session (12 hours, or 2 hours idle);
- writes need the session's CSRF token, which the web app sends for you;
- failed sign-ins are limited to 5 per client per 15 minutes;
- `adj owner set-password` again changes the password and signs every session out.

See [ADR 0015](adr/0015-collection-login-and-alerts.md) for the details.
