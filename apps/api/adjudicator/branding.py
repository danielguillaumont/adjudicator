"""Product naming lives here so a rename is one change (see docs/adr/0001-name.md)."""

from __future__ import annotations

from typing import Final

PRODUCT_NAME: Final = "Adjudicator"
PRODUCT_TAGLINE: Final = "Tamper-evident security evidence for Microsoft 365."
CLI_NAME: Final = "adjudicator"
CLI_ALIAS: Final = "adj"

ACCESS_MODULE_NAME: Final = "Excommunicado"
ACCESS_MODULE_LABEL: Final = "Access reviews"
ACCESS_MODULE_TAGLINE: Final = "Access reviews for every Entra tenant, not just the ones with P2."

# Every themed term is shown with a plain-English label next to it.
THEMED_TERMS: Final[dict[str, str]] = {
    "Ledger": "Evidence history",
    "Docket": "Control and its evidence",
    "Ruling": "Attestation",
    "Writ": "Evidence pack",
    "Excommunicado": "Access reviews",
    "Campaign": "Access review",
    "Excommunication": "Approved revocation",
}


def themed(term: str) -> str:
    """Return a themed term with its plain label, e.g. ``"Ruling (attestation)"``."""
    plain = THEMED_TERMS[term]
    return f"{term} ({plain.lower()})"
