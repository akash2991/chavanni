import type { components } from "../api/schema";

type AccountDto = components["schemas"]["AccountDto"];

export function isBalanceAsset(kind: string): boolean {
  return kind === "epf" || kind === "ppf" || kind === "fixed_deposit";
}

/** The kinds of account each asset can be entered in by hand; the server checks the same. */
function accountKinds(assetKind: string, isin?: string): string[] {
  if (assetKind === "nps") return [];
  if (assetKind === "custom") {
    return isin && isin.trim() ? ["demat", "broker"] : ["fixed_income"];
  }
  if (isBalanceAsset(assetKind)) return ["fixed_income"];
  return assetKind === "mutual_fund" ? ["mf_folio", "demat", "broker"] : ["demat", "broker"];
}

/** The accounts of this person that can hold this kind of asset. */
export function manualAccountChoices(
  accounts: AccountDto[],
  pan: string,
  assetKind: string,
  isin?: string
): AccountDto[] {
  const kinds = accountKinds(assetKind, isin);
  return accounts.filter((a) => a.owner_pan === pan && kinds.includes(a.kind));
}

/** The picked account, or "" when it no longer fits the chosen person and asset kind. */
export function chosenAccountId(
  accounts: AccountDto[],
  form: { pan: string; kind: string; account_id: string; isin?: string }
): string {
  const kinds = accountKinds(form.kind, form.isin);
  const fits = accounts
    .filter((a) => a.owner_pan === form.pan && kinds.includes(a.kind))
    .some(
    (a) => String(a.id) === form.account_id
  );
  return fits ? form.account_id : "";
}


const EVENT_TYPES_BY_KIND: Record<string, string[]> = {
  equity: ["BUY", "SELL", "OPENING_LOT", "DIVIDEND", "TRANSFER_IN", "TRANSFER_OUT", "RSU_VEST"],
  etf: ["BUY", "SELL", "OPENING_LOT", "DIVIDEND", "TRANSFER_IN", "TRANSFER_OUT"],
  mutual_fund: ["BUY", "SELL", "OPENING_LOT", "DIVIDEND", "TRANSFER_IN", "TRANSFER_OUT"],
  custom: ["BUY", "SELL", "OPENING_LOT", "DIVIDEND", "INTEREST", "VALUATION"],
  sgb: ["SGB_ISSUE", "BUY", "SELL", "OPENING_LOT", "INTEREST", "TRANSFER_IN", "TRANSFER_OUT"],
  epf: ["CONTRIBUTION", "INTEREST", "VALUATION", "OPENING_LOT", "WITHDRAWAL"],
  ppf: ["CONTRIBUTION", "INTEREST", "VALUATION", "OPENING_LOT", "WITHDRAWAL"],
  fixed_deposit: ["CONTRIBUTION", "INTEREST", "WITHDRAWAL"],
  nps: ["BUY"],
};

/** An Indian ISIN that isn't a share's, a trust's or a fund's; the server checks the same. */
function isBondIsin(isin?: string | null): boolean {
  const code = (isin ?? "").trim().toUpperCase();
  return (
    /^IN[0-9A-Z]{9}[0-9]$/.test(code) &&
    !code.startsWith("INF") &&
    !/^IN[E89].{4}(01|20|23|25)/.test(code)
  );
}

/** What a bond held as a stock or a custom asset can have besides its kind's own entries. */
function bondEventTypes(kind: string, isin?: string | null): string[] {
  return (kind === "equity" || kind === "custom") && isBondIsin(isin)
    ? ["INTEREST", "PRINCIPAL_REPAYMENT"]
    : [];
}

/** The event types the entry form offers for one asset kind (all accepted by the server). */
export function eventTypesForKind(kind: string, isin?: string | null): string[] {
  const types = EVENT_TYPES_BY_KIND[kind] ?? EVENT_TYPES_BY_KIND.equity;
  return [...new Set([...types, ...bondEventTypes(kind, isin)])];
}

/** The event type for a kind: keep the current one when it fits, otherwise use that kind's default. */
export function eventTypeForKind(kind: string, current: string, isin?: string | null): string {
  if (kind === "sgb") return "SGB_ISSUE";
  const allowed = eventTypesForKind(kind, isin);
  if (allowed.includes(current)) return current;
  if (isBalanceAsset(kind)) return "CONTRIBUTION";
  return "BUY";
}

const EXTRA_EDIT_EVENT_TYPES_BY_KIND: Record<string, string[]> = {
  equity: ["RSU_VEST"],
  etf: [],
  mutual_fund: [
    "SWITCH_IN",
    "SWITCH_IN_MERGER",
    "SWITCH_OUT",
    "REDEMPTION",
    "DIVIDEND_REINVEST",
    "SEGREGATION",
  ],
  custom: ["TRANSFER_IN", "TRANSFER_OUT"],
  sgb: ["REDEMPTION"],
  epf: [],
  ppf: [],
  fixed_deposit: [],
  nps: [],
};

const EDIT_EVENT_TYPES = [
  "OPENING_LOT",
  "BUY",
  "SELL",
  "SWITCH_IN",
  "SWITCH_IN_MERGER",
  "SEGREGATION",
  "SWITCH_OUT",
  "REDEMPTION",
  "DIVIDEND",
  "DIVIDEND_REINVEST",
  "INTEREST",
  "CONTRIBUTION",
  "WITHDRAWAL",
  "TRANSFER_IN",
  "TRANSFER_OUT",
  "SGB_ISSUE",
  "RSU_VEST",
];

/**
 * Event types the edit form offers for one asset kind, built from the same per-kind list as add
 * unioned with valid imported/ledger types for that kind; always keeps the row's current type
 * visible (including legacy rows). A statement's opening balance keeps its type: it adds only the
 * units no other record explains.
 */
export function editEventTypesForKind(
  kind: string | null | undefined,
  current: string,
  statementBalance = false,
  isin?: string | null
): string[] {
  if (statementBalance) return ["OPENING_LOT"];
  const k = (kind ?? "").toLowerCase();
  let types: string[];
  if (k in EVENT_TYPES_BY_KIND) {
    types = eventTypesForKind(k, isin);
    for (const extra of EXTRA_EDIT_EVENT_TYPES_BY_KIND[k] ?? []) {
      if (!types.includes(extra)) types.push(extra);
    }
  } else {
    types = [...EDIT_EVENT_TYPES];
  }
  if (current && !types.includes(current)) types.push(current);
  return types;
}
