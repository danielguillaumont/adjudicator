/** Product naming lives here so a rename is one change (see docs/adr/0001-name.md). */
export const PRODUCT_NAME = "Adjudicator";
export const PRODUCT_TAGLINE = "Tamper-evident security evidence for Microsoft 365.";
export const PRODUCT_VERSION = "1.0.0-dev";
export const BRAND_INITIAL = "A";

export const ACCESS_MODULE_NAME = "Excommunicado";
export const ACCESS_MODULE_LABEL = "Access reviews";
export const ACCESS_MODULE_TAGLINE = "Access reviews for every Entra tenant, not just the ones with P2.";

/** Every themed term is shown with a plain-English label beside it. */
export const THEMED_TERMS = {
  Ledger: "Evidence history",
  Docket: "Control and its evidence",
  Ruling: "Attestation",
  Writ: "Evidence pack",
  Excommunicado: "Access reviews",
  Campaign: "Access review",
  Excommunication: "Approved revocation",
} as const;

export type ThemedTerm = keyof typeof THEMED_TERMS;

export function plainLabel(term: ThemedTerm): string {
  return THEMED_TERMS[term];
}
