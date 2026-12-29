import type { components } from "../api/schema";
import {
  ACQUIRED_ON_EVENT_TYPES,
  ACQUISITION_EVENT_TYPES,
  eventEditDisabledReason,
} from "./holdingsPanel";
import { eventTypeLabel } from "./labels";
import { editEventTypesForKind } from "./manualAccounts";
import { currencySymbol, manualFieldPlan } from "./manualEntry";

type RecentEventDto = components["schemas"]["RecentEventDto"];
type BulkEditChangesDto = components["schemas"]["BulkEditChangesDto"];

export const MAX_BULK_EDIT_ROWS = 200;

export interface LockedBulkEditRow {
  event: RecentEventDto;
  reason: string;
}

export interface BulkEditPartition {
  editable: RecentEventDto[];
  locked: LockedBulkEditRow[];
}

export interface RsuVestOption {
  value: string;
  label: string;
}

export interface BulkEditEligibility {
  eventType: {
    show: boolean;
    allowedTypes: string[];
  };
  fees: {
    show: boolean;
    currency: string;
    disabledReason: string | null;
  };
  costKnown: {
    show: boolean;
    canMarkUnknown: boolean;
    note: string | null;
  };
  acquiredOn: {
    show: boolean;
  };
  linkedVestKey: {
    show: boolean;
    options: RsuVestOption[];
    canUnlinkOnly: boolean;
    hasAnyLinked: boolean;
  };
  grantNumber: {
    show: boolean;
  };
  dividendTaxCountry: {
    show: boolean;
  };
  hasAnyField: boolean;
}

export type BulkFieldMode = "unchanged" | "set" | "clear";

export interface BulkEditDraft {
  eventTypeMode: "unchanged" | "set";
  eventType: string;
  feesMode: "unchanged" | "set";
  fees: string;
  costKnownMode: "unchanged" | "unknown";
  acquiredOnMode: BulkFieldMode;
  acquiredOn: string;
  linkedVestKeyMode: BulkFieldMode;
  linkedVestKey: string;
  grantNumberMode: BulkFieldMode;
  grantNumber: string;
  dividendTaxCountryMode: BulkFieldMode;
  dividendTaxCountry: string;
}

export function initialBulkEditDraft(): BulkEditDraft {
  return {
    eventTypeMode: "unchanged",
    eventType: "",
    feesMode: "unchanged",
    fees: "",
    costKnownMode: "unchanged",
    acquiredOnMode: "unchanged",
    acquiredOn: "",
    linkedVestKeyMode: "unchanged",
    linkedVestKey: "",
    grantNumberMode: "unchanged",
    grantNumber: "",
    dividendTaxCountryMode: "unchanged",
    dividendTaxCountry: "",
  };
}

function isStatementOpening(ev: Pick<RecentEventDto, "event_type" | "statement_units">): boolean {
  return ev.event_type === "OPENING_LOT" && ev.statement_units != null;
}

function normalizeCurrency(ev: Pick<RecentEventDto, "currency">): string {
  return (ev.currency || "INR").trim().toUpperCase();
}

function hasForeignDividendTax(
  ev: Pick<RecentEventDto, "foreign_tax_withheld" | "dividend_tax_date" | "dividend_tax_country">
): boolean {
  return Boolean(
    ev.foreign_tax_withheld || ev.dividend_tax_date || ev.dividend_tax_country
  );
}

/** Split selected rows into editable rows and locked rows with their exact disabled reason. */
export function partitionBulkEditRows(events: readonly RecentEventDto[]): BulkEditPartition {
  const editable: RecentEventDto[] = [];
  const locked: LockedBulkEditRow[] = [];
  for (const ev of events) {
    const reason = eventEditDisabledReason(ev);
    if (reason) locked.push({ event: ev, reason });
    else editable.push(ev);
  }
  return { editable, locked };
}

/** Matching un-withheld RSU vest options when all editable rows share one instrument and owner. */
export function rsuVestOptionsForSelection(
  editable: readonly RecentEventDto[],
  allEvents: readonly RecentEventDto[]
): { options: RsuVestOption[]; singleInstrumentOwner: boolean } {
  if (editable.length === 0) return { options: [], singleInstrumentOwner: false };
  const first = editable[0];
  const instId = first.instrument_id;
  const pan = first.owner_pan ?? "";
  const singleInstrumentOwner = editable.every(
    (ev) => ev.instrument_id === instId && (ev.owner_pan ?? "") === pan
  );
  if (!singleInstrumentOwner) {
    return { options: [], singleInstrumentOwner: false };
  }
  const seen = new Set<string>();
  const options: RsuVestOption[] = [];
  for (const ev of allEvents) {
    if (
      ev.instrument_id !== instId ||
      (ev.owner_pan ?? "") !== pan ||
      ev.event_type !== "RSU_VEST" ||
      !ev.rsu_vest_key
    ) {
      continue;
    }
    const withheld = Number(ev.withheld_shares ?? "0");
    if (Number.isFinite(withheld) && withheld > 0) continue;
    if (seen.has(ev.rsu_vest_key)) continue;
    seen.add(ev.rsu_vest_key);
    const grantText = ev.grant_number ? ` · Grant ${ev.grant_number}` : "";
    options.push({
      value: ev.rsu_vest_key,
      label: `${ev.trade_date} (${ev.quantity} sh${grantText})`,
    });
  }
  options.sort((a, b) => a.label.localeCompare(b.label));
  return { options, singleInstrumentOwner: true };
}

/** Compute which uniform fields are valid for every editable row in the selection. */
export function computeBulkEditEligibility(
  editable: readonly RecentEventDto[],
  allEvents: readonly RecentEventDto[],
  eventTypeOverride?: string
): BulkEditEligibility {
  const empty: BulkEditEligibility = {
    eventType: { show: false, allowedTypes: [] },
    fees: { show: false, currency: "INR", disabledReason: null },
    costKnown: { show: false, canMarkUnknown: false, note: null },
    acquiredOn: { show: false },
    linkedVestKey: { show: false, options: [], canUnlinkOnly: false, hasAnyLinked: false },
    grantNumber: { show: false },
    dividendTaxCountry: { show: false },
    hasAnyField: false,
  };
  if (editable.length === 0) return empty;

  let allowedTypes: string[] = [];
  for (let i = 0; i < editable.length; i++) {
    const ev = editable[i];
    const rowTypes = editEventTypesForKind(ev.instrument_kind, ev.event_type, isStatementOpening(ev));
    if (i === 0) {
      allowedTypes = [...rowTypes];
    } else {
      const rowSet = new Set(rowTypes);
      allowedTypes = allowedTypes.filter((t) => rowSet.has(t));
    }
  }
  const showEventType = allowedTypes.some((t) => editable.some((ev) => ev.event_type !== t));

  const override = eventTypeOverride && allowedTypes.includes(eventTypeOverride)
    ? eventTypeOverride
    : null;
  const effectiveType = (ev: RecentEventDto): string => override ?? ev.event_type;

  const allUnitMode = editable.every(
    (ev) => manualFieldPlan(ev.instrument_kind ?? "", effectiveType(ev)).mode === "units"
  );
  const currencies = Array.from(new Set(editable.map(normalizeCurrency)));
  const singleCurrency = currencies.length === 1;
  const feesShow = allUnitMode && singleCurrency;
  const feesDisabledReason =
    allUnitMode && !singleCurrency
      ? "Select transactions in one currency to edit fees in bulk."
      : null;

  const allAcquisition = editable.every((ev) => ACQUISITION_EVENT_TYPES.has(effectiveType(ev)));
  const anyCostKnown = editable.some((ev) => Boolean(ev.cost_known));
  const anyCostUnknown = editable.some((ev) => !ev.cost_known);
  const costKnownShow = allAcquisition && anyCostKnown;
  const costKnownNote =
    allAcquisition && anyCostUnknown
      ? "To mark cost known, enter each transaction's actual cost individually."
      : null;

  const acquiredOnShow = editable.every((ev) => ACQUIRED_ON_EVENT_TYPES.has(effectiveType(ev)));

  const allSells = editable.every((ev) => effectiveType(ev) === "SELL");
  const hasAnyLinked = editable.some((ev) => Boolean(ev.linked_vest_key));
  const vestInfo = allSells
    ? rsuVestOptionsForSelection(editable, allEvents)
    : { options: [], singleInstrumentOwner: false };
  const linkedVestShow = allSells && (vestInfo.options.length > 0 || hasAnyLinked);
  const canUnlinkOnly = linkedVestShow && vestInfo.options.length === 0 && hasAnyLinked;

  const grantNumberShow = editable.every((ev) => {
    const t = effectiveType(ev);
    if (t !== "RSU_VEST" && t !== "SELL") return false;
    const kind = (ev.instrument_kind ?? "").toLowerCase();
    return kind === "equity" || Boolean(ev.grant_number || ev.rsu_vest_key || ev.linked_vest_key);
  });

  const dividendTaxCountryShow = editable.every(
    (ev) =>
      effectiveType(ev) === "DIVIDEND" &&
      (normalizeCurrency(ev) !== "INR" || hasForeignDividendTax(ev))
  );

  const hasAnyField =
    showEventType ||
    feesShow ||
    costKnownShow ||
    acquiredOnShow ||
    linkedVestShow ||
    grantNumberShow ||
    dividendTaxCountryShow;

  return {
    eventType: { show: showEventType, allowedTypes },
    fees: {
      show: feesShow,
      currency: singleCurrency ? currencies[0] : "INR",
      disabledReason: feesDisabledReason,
    },
    costKnown: { show: costKnownShow, canMarkUnknown: costKnownShow, note: costKnownNote },
    acquiredOn: { show: acquiredOnShow },
    linkedVestKey: {
      show: linkedVestShow,
      options: vestInfo.options,
      canUnlinkOnly,
      hasAnyLinked,
    },
    grantNumber: { show: grantNumberShow },
    dividendTaxCountry: { show: dividendTaxCountryShow },
    hasAnyField,
  };
}

/** Build the API `changes` payload from draft state, dropping any ineligible or unchanged fields. */
export function buildBulkEditChanges(
  draft: BulkEditDraft,
  eligibility: BulkEditEligibility
): BulkEditChangesDto {
  const changes: BulkEditChangesDto = {};
  if (
    eligibility.eventType.show &&
    draft.eventTypeMode === "set" &&
    draft.eventType &&
    eligibility.eventType.allowedTypes.includes(draft.eventType)
  ) {
    changes.event_type = draft.eventType;
  }
  if (eligibility.fees.show && draft.feesMode === "set") {
    changes.fees = draft.fees.trim();
  }
  if (eligibility.costKnown.show && draft.costKnownMode === "unknown") {
    changes.cost_known = false;
  }
  if (eligibility.acquiredOn.show) {
    if (draft.acquiredOnMode === "clear") changes.acquired_on = "";
    else if (draft.acquiredOnMode === "set" && draft.acquiredOn.trim()) {
      changes.acquired_on = draft.acquiredOn.trim();
    }
  }
  if (eligibility.linkedVestKey.show) {
    if (draft.linkedVestKeyMode === "clear") changes.linked_vest_key = "";
    else if (draft.linkedVestKeyMode === "set" && draft.linkedVestKey) {
      changes.linked_vest_key = draft.linkedVestKey;
    }
  }
  if (eligibility.grantNumber.show) {
    if (draft.grantNumberMode === "clear") changes.grant_number = "";
    else if (draft.grantNumberMode === "set" && draft.grantNumber.trim()) {
      changes.grant_number = draft.grantNumber.trim();
    }
  }
  if (eligibility.dividendTaxCountry.show) {
    if (draft.dividendTaxCountryMode === "clear") changes.dividend_tax_country = "";
    else if (draft.dividendTaxCountryMode === "set" && draft.dividendTaxCountry.trim()) {
      changes.dividend_tax_country = draft.dividendTaxCountry.trim();
    }
  }
  return changes;
}

/** True when any visible field is in "set" mode with an empty value (which must not silently clear). */
export function hasIncompleteSetField(
  draft: BulkEditDraft,
  eligibility: BulkEditEligibility
): boolean {
  if (eligibility.eventType.show && draft.eventTypeMode === "set" && !draft.eventType) {
    return true;
  }
  if (eligibility.fees.show && draft.feesMode === "set" && !draft.fees.trim()) {
    return true;
  }
  if (eligibility.acquiredOn.show && draft.acquiredOnMode === "set" && !draft.acquiredOn.trim()) {
    return true;
  }
  if (
    eligibility.linkedVestKey.show &&
    draft.linkedVestKeyMode === "set" &&
    !draft.linkedVestKey
  ) {
    return true;
  }
  if (
    eligibility.grantNumber.show &&
    draft.grantNumberMode === "set" &&
    !draft.grantNumber.trim()
  ) {
    return true;
  }
  if (
    eligibility.dividendTaxCountry.show &&
    draft.dividendTaxCountryMode === "set" &&
    !draft.dividendTaxCountry.trim()
  ) {
    return true;
  }
  return false;
}

export function feesLabelForCurrency(currency: string): string {
  return `Fees (${currencySymbol(currency)})`;
}

export function bulkDiffFieldLabel(field: string): string {
  switch (field) {
    case "event_type":
      return "Event type";
    case "fees":
      return "Fees";
    case "cost_known":
      return "Cost known";
    case "acquired_on":
      return "Purchase date";
    case "linked_vest_key":
      return "Linked RSU vest";
    case "grant_number":
      return "Grant number";
    case "dividend_tax_country":
      return "Dividend tax country";
    case "amount":
      return "Amount";
    case "price":
      return "Price";
    case "quantity":
      return "Quantity";
    default:
      return field.replace(/_/g, " ");
  }
}

export function formatBulkDiffValue(field: string, value: string): string {
  if (!value) return "—";
  if (field === "event_type") return eventTypeLabel(value);
  if (field === "cost_known") return value === "true" ? "Known" : "Unknown";
  return value;
}
