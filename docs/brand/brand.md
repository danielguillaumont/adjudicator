# Adjudicator brand

Adjudicator should look like what it is: a quiet, careful record keeper. The theme is a nod, never a costume. It's in the names (Ledger, Docket, Ruling, Writ, Excommunicado) and a little gold, not in imagery.

## The mark

![The Adjudicator seal](mark.svg)

A wax seal pressed with three chain links. The seal is the signature; the links are the hash chain: each ledger entry is bound to the one before it. A ring of small ticks around the rim stands for the entries themselves.

| File | Use |
| --- | --- |
| [`mark.svg`](mark.svg) | The seal in colour. The default everywhere. |
| [`mark-mono.svg`](mark-mono.svg) | One colour (`currentColor`), the impression cut out. For print, embossing and single-colour contexts. |
| [`excommunicado.svg`](excommunicado.svg) | **Excommunicado (access reviews)** sub-mark: the same seal, cut through the middle link, the halves pulled apart. Use it only for access reviews. |
| [`favicon.svg`](favicon.svg), [`favicon.ico`](favicon.ico), `icon-*.png` | Small sizes: the rim ticks are dropped so the links stay legible at 16 px. |
| [`wordmark-light.svg`](wordmark-light.svg) / [`wordmark-dark.svg`](wordmark-dark.svg) | "ADJUDICATOR" in Cormorant Garamond SemiBold, outlined, for dark and light backgrounds. |
| [`lockup-light.svg`](lockup-light.svg) / [`lockup-dark.svg`](lockup-dark.svg) | Seal and wordmark together (README header, site). |
| [`social-preview.png`](social-preview.png) | 1280×640 social card. Upload it in the repository settings (Settings → General → Social preview). |

The artwork is original, drawn in code by [`scripts/brand/build_brand.py`](../../scripts/brand/build_brand.py) and rendered by [`scripts/brand/render_brand.mjs`](../../scripts/brand/render_brand.mjs). Both also refresh the web app's copies (`apps/web/public/brand/`, `apps/web/src/app/icon.svg`, `favicon.ico`, `apple-icon.png`). Change the scripts, not the files.

```powershell
# PowerShell, from the repository root (after npm ci in apps/web)
py -3.12 -m venv .brandenv
.\.brandenv\Scripts\pip install -r scripts\brand\requirements.txt
.\.brandenv\Scripts\python scripts\brand\build_brand.py
node scripts\brand\render_brand.mjs
```

```bash
# bash
python3.12 -m venv .brandenv && .brandenv/bin/pip install -r scripts/brand/requirements.txt
.brandenv/bin/python scripts/brand/build_brand.py
node scripts/brand/render_brand.mjs
```

## Palette

From [`apps/web/src/app/globals.css`](../../apps/web/src/app/globals.css). Don't add colours; pick from these.

| Token | Hex | Use |
| --- | --- | --- |
| canvas | `#0b0d0e` | Page background (dark, the default) |
| surface | `#131619` | Cards, panels, code |
| border | `#2c3237` | Lines and outlines |
| text-primary | `#f1eee7` | Body text on dark |
| text-secondary | `#b8b3aa` | Supporting text |
| text-muted | `#948f87` | Captions, metadata (6.1:1 on canvas) |
| gold | `#b89a5b` | The seal, primary buttons, accents, links on dark (7.3:1 on canvas) |
| gold-muted | `#756441` | Underlines and quiet accents |
| document-bg | `#f1ece1` | Light theme and evidence reports |
| document-text | `#26231e` | Text on light (13.3:1) |
| document-secondary | `#625c52` | Supporting text on light |
| document-accent | `#8c713d` | Seal shading and underlines on light. **Not for text** (3.9:1). |

Status colours (success, warning, danger, info) are for statuses only, never decoration.

## Type

- **Display:** Cormorant Garamond (500, 600). Headings, the wordmark, big numbers.
- **Interface:** Geist (variable). Everything else.
- **Technical:** Geist Mono. IDs, hashes, commands, the status ticker.

All three are under the SIL Open Font License 1.1 and self-hosted; no font CDN.

## Do

- Put the plain label next to every themed term, every time: **Ledger (evidence history)**, **Docket (a control and its evidence)**, **Ruling (attestation)**, **Writ (evidence pack)**, **Excommunicado (access reviews)**, **Campaign (access review)**, **Excommunication (approved revocation)**.
- Use named statuses with reasons: Satisfied, Partial, Failing, No evidence, Stale, Excepted; Unreviewed, Current, Stale for access. No percentage scores.
- Keep copy short and plain. One sentence of caveat where it matters.
- Show fictional data only: Harbourline Dental Group (fictional), `harbourline.example`.
- Keep clear space around the seal of at least a quarter of its width.

## Don't

- Use film imagery, characters, logos, fonts, coins, guns, hotel motifs or quotes. The theme stays in the words.
- Recolour, rotate, stretch or outline the seal, or add effects (shadows, glows, gradients).
- Use the cut Excommunicado seal for anything except access reviews.
- Use gold for body text on light backgrounds, or status colours as decoration.
- Show a themed term on its own.
